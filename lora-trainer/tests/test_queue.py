import logging
import threading
import time
from datetime import UTC, datetime, timedelta
from concurrent.futures import ThreadPoolExecutor

import pytest
from backend import queue, runs
from backend.errors import Invalid

from .conftest import ULID
from .dataset_support import OWNER
from .run_support import at, create, move, user

SLOW_READ = 0.05
LEFT_THE_SLOT = (runs.INTERRUPTED, runs.SELECTING, runs.FAILED, runs.CANCELLED)


class Launcher:
    def __init__(self, failing=()):
        self.failing = set(failing)
        self.launched = []

    def __call__(self, run):
        self.launched.append(run["id"])
        if run["id"] in self.failing:
            raise RuntimeError("no engine")


def ids(rows):
    return [row["id"] for row in rows]


def test_nothing_is_active_or_waiting_at_first(trainers):
    assert (queue.active(), queue.waiting(), queue.take()) == (None, [], None)


def test_runs_wait_in_order_of_arrival(trainers):
    created = [create(), create(), create()]

    assert queue.waiting() == created


def test_take_starts_preparing_the_first_waiting_run(trainers):
    first, second = create(), create()

    taken = queue.take()

    assert (taken["id"], taken["state"]) == (first["id"], runs.PREPARING)
    assert queue.active() == taken
    assert queue.waiting() == [second]


@pytest.mark.parametrize("state", runs.ACTIVE)
def test_a_run_that_holds_the_slot_keeps_it(trainers, state):
    holder = at(state)
    waiting = create()

    taken = queue.take()

    assert queue.active()["id"] == holder["id"]
    assert queue.waiting() == [waiting]
    assert taken is None or taken["id"] == holder["id"]


@pytest.mark.parametrize("state", runs.RUNNING)
def test_nothing_is_taken_while_a_run_is_running(trainers, state):
    at(state)
    create()

    assert queue.take() is None


def test_a_run_that_gave_the_card_away_is_taken_again_before_the_runs_that_wait(trainers):
    paused = at(runs.YIELDED)
    create()

    taken = queue.take()

    assert (taken["id"], taken["state"]) == (paused["id"], runs.PREPARING)


@pytest.mark.parametrize("state", LEFT_THE_SLOT)
def test_the_next_run_is_taken_once_the_active_run_leaves_the_slot(trainers, state):
    holder = at(runs.TRAINING)
    waiting = create()
    move(holder, state)

    assert queue.take()["id"] == waiting["id"]


def test_active_gives_the_oldest_when_several_runs_hold_the_slot(trainers):
    oldest = at(runs.TRAINING)
    at(runs.YIELDED)

    assert queue.active()["id"] == oldest["id"]


def test_a_resumed_run_goes_behind_the_runs_already_waiting(trainers):
    resumed = at(runs.INTERRUPTED)
    first, second = create(), create()

    runs.resume(user(OWNER), resumed["id"])

    assert ids(queue.waiting()) == [first["id"], second["id"], resumed["id"]]


def test_a_cancelled_queued_run_is_skipped(trainers):
    cancelled, waiting = create(), create()
    runs.cancel(user(OWNER), cancelled["id"])

    assert queue.take()["id"] == waiting["id"]


def test_position_is_the_place_in_the_waiting_line(trainers):
    first, second = create(), create()

    assert (queue.position(first["id"]), queue.position(second["id"])) == (0, 1)


@pytest.mark.parametrize("state", [state for state in runs.STATES if state != runs.QUEUED])
def test_a_run_that_is_not_queued_has_no_position(trainers, state):
    assert queue.position(at(state)["id"]) is None


def test_an_unknown_run_has_no_position(trainers):
    assert queue.position(ULID) is None


def test_pump_launches_exactly_one_run(trainers):
    first, second = create(), create()
    launch = Launcher()

    launched = queue.pump(launch)

    assert (launched["id"], launched["state"]) == (first["id"], runs.PREPARING)
    assert launch.launched == [first["id"]]
    assert queue.waiting() == [second]


def test_pump_launches_nothing_while_a_run_is_active(trainers):
    first, second = create(), create()
    launch = Launcher()
    queue.pump(launch)

    assert queue.pump(launch) is None
    assert launch.launched == [first["id"]]
    assert queue.waiting() == [second]


def test_pump_launches_nothing_when_nothing_waits(trainers):
    launch = Launcher()

    assert queue.pump(launch) is None
    assert launch.launched == []


def test_a_failing_launch_fails_that_run_and_launches_the_next(trainers, caplog):
    broken, working = create(), create()
    launch = Launcher(failing={broken["id"]})

    with caplog.at_level(logging.ERROR, logger="plugins.lora-trainer"):
        launched = queue.pump(launch)

    failed = runs.find(broken["id"])
    assert launched["id"] == working["id"]
    assert launch.launched == [broken["id"], working["id"]]
    assert (failed["state"], failed["error_code"], failed["error_message"]) == (
        runs.FAILED, "launch_failed", "The training engine could not be started",
    )
    assert [record.exc_info is not None for record in caplog.records if record.name == "plugins.lora-trainer"] == [True]


def test_a_launch_refused_for_a_reason_the_user_can_read_fails_the_run_with_that_reason(trainers):
    refused, working = create(), create()
    reason = Invalid("model_not_available", "A base model file of this run is no longer available.")

    def launch(run):
        if run["id"] == refused["id"]:
            raise reason

    launched = queue.pump(launch)

    failed = runs.find(refused["id"])
    assert launched["id"] == working["id"]
    assert (failed["state"], failed["error_code"], failed["error_message"]) == (runs.FAILED, reason.code, reason.message)


def test_pump_gives_none_when_every_launch_fails(trainers):
    created = [create(), create()]
    launch = Launcher(failing=ids(created))

    assert queue.pump(launch) is None
    assert [runs.find(run_id)["state"] for run_id in ids(created)] == [runs.FAILED, runs.FAILED]


def test_two_threads_taking_at_once_get_the_waiting_run_only_once(trainers, monkeypatch):
    waiting = create()
    barrier = threading.Barrier(2)
    read = runs.in_states

    def slow_read(states):
        rows = read(states)
        time.sleep(SLOW_READ)
        return rows

    def take():
        barrier.wait()
        return queue.take()

    monkeypatch.setattr(runs, "in_states", slow_read)
    with ThreadPoolExecutor(max_workers=2) as pool:
        taken = [future.result() for future in [pool.submit(take) for _ in range(2)]]

    assert ids(run for run in taken if run is not None) == [waiting["id"]]
    assert taken.count(None) == 1


NOW = datetime(2026, 12, 21, 1, 0, tzinfo=UTC)


def later(minutes=0, hours=0):
    return NOW + timedelta(minutes=minutes, hours=hours)


@pytest.fixture
def idle(monkeypatch):
    seconds = {"value": 3600.0}
    monkeypatch.setattr(queue.gpu_guard, "idle_seconds", lambda now: seconds["value"])
    return seconds


def test_a_run_with_a_start_time_waits_for_it_and_lets_the_runs_behind_it_go_first(trainers, idle):
    delayed = runs.insert(OWNER, ULID, "m", "a" * 64, {}, start_after=later(hours=2))
    plain = create()

    assert delayed["start_after"] == runs.stamp(later(hours=2))
    assert queue.take(NOW)["id"] == plain["id"]
    runs.transition(plain["id"], runs.CANCELLED)
    assert queue.take(later(hours=2, minutes=-1)) is None
    assert queue.take(later(hours=2))["id"] == delayed["id"]


def test_a_run_that_waits_for_a_free_card_starts_once_the_card_was_free_long_enough(trainers, idle):
    waiting = runs.insert(OWNER, ULID, "m", "a" * 64, {}, idle_minutes=30)
    idle["value"] = 30 * 60 - 1

    assert queue.take(NOW) is None
    assert queue.position(waiting["id"]) == 0
    idle["value"] = 30 * 60
    assert queue.take(NOW)["id"] == waiting["id"]


def test_both_conditions_must_hold_before_a_delayed_run_starts(trainers, idle):
    both = runs.insert(OWNER, ULID, "m", "a" * 64, {}, start_after=later(hours=1), idle_minutes=10)
    idle["value"] = 0

    assert queue.take(later(hours=1)) is None
    idle["value"] = 600
    assert queue.take(later(minutes=59)) is None
    assert queue.take(later(hours=1))["id"] == both["id"]


def test_pump_passes_its_clock_to_take(trainers, idle):
    runs.insert(OWNER, ULID, "m", "a" * 64, {}, start_after=later(hours=1))
    launcher = Launcher()

    assert queue.pump(launcher, NOW) is None and launcher.launched == []
    assert queue.pump(launcher, later(hours=1)) is not None and len(launcher.launched) == 1
