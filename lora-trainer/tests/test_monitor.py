import asyncio
import logging
from concurrent.futures import Future
from datetime import UTC, datetime, timedelta

import pytest
from backend import gpu_guard, launcher, monitor, paths, queue, run_config, runs
from engine.protocol import (
    CACHING_LATENTS, CACHING_TEXT, CHECKPOINT, CONTROL_DIR, COUNT, DONE, ENCODING, ERROR, EVENTS_FILE, EXPORTING, FAILED, FINISHED,
    PHASE, PROGRESS, SAMPLING, STARTED, STATE_FILE, STOP, STOPPED, TRAINING, YIELD, YIELDED, Control, EventWriter, read_state,
)

from .dataset_support import OWNER
from .fixtures import FAKE_MODULE, FAKE_PATH, configure, events_of, interpreter_of, lingers, of_type, reaping, recorded_children, wait_until
from .gpu_support import INVALIDATE, READ, card  # noqa: F401
from .run_support import at, create, user

LOGGER = "plugins.lora-trainer"
QUICK = {"steps": 3, "step_seconds": 0.01}
LONG_RUN = {"steps": 1000, "step_seconds": 0.01, "checkpoint_every": 1000}
SHORT_GRACE = 0.3
LONG_GRACE = 15
SHOWN = ("out_of_memory", "data", "weights", "numeric")
HIDDEN = ("config", "core_contract", "internal", "unheard_of")
ENGINE_MESSAGE = "the device ran out of memory at /srv/models/base.safetensors"
STATE_TIME = datetime(2026, 3, 1, 12, 0, 0, tzinfo=UTC)
JUST_FRESH = timedelta(seconds=29)
JUST_STALE = timedelta(seconds=31)
VOLATILE = ("id", "created_at", "updated_at", "started_at", "queued_at", "finished_at")


@pytest.fixture
def reaper():
    yield from reaping()


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch, card):  # noqa: F811
    monkeypatch.setattr(monitor, "ENGINES", {})
    monkeypatch.setattr(monitor, "SUBSCRIBERS", [])
    monkeypatch.setattr(monitor, "HALTED", monitor.threading.Event())
    monkeypatch.setattr(monitor, "WATCHER", None)


@pytest.fixture
def options():
    return {}


@pytest.fixture
def engines(trainers, reaper, options, monkeypatch):
    real_start = launcher.start

    def start(run_dir):
        engine = real_start(run_dir, module=FAKE_MODULE, python_path=FAKE_PATH, cwd=run_dir.parent)
        reaper.track(engine.process, run_dir)
        return engine

    def write(run, run_dir):
        configure(run_dir, **options)

    monkeypatch.setattr(launcher, "start", start)
    monkeypatch.setattr(run_config, "write", write)
    yield monitor.ENGINES
    for tracked in list(monitor.ENGINES.values()):
        launcher.kill(tracked.engine)


def folder(run):
    return paths.run_dir(paths.roots(), run["id"]).absolute()


def ticking(run, predicate):
    def check():
        monitor.tick()
        current = runs.find(run["id"])
        return current if predicate(current) else None

    return wait_until(check)


def until_state(run, *states):
    return ticking(run, lambda current: current["state"] in states)


def write_events(run, *events):
    folder(run).mkdir(parents=True, exist_ok=True)
    writer = EventWriter(folder(run))
    for event_type, fields in events:
        writer.emit(event_type, **fields)


def started():
    return STARTED, {"pid": 1}


def finished(status, step=0):
    return FINISHED, {"status": status, "step": step}


def error_event(error_class, message=ENGINE_MESSAGE):
    return ERROR, {"class": error_class, "message": message, "detail": None}


def events_size(run):
    return (folder(run) / EVENTS_FILE).stat().st_size


def steps_of(run):
    return [row["step"] for row in runs.checkpoints_of(run["id"])]


def test_a_full_run_driven_by_ticks_ends_selecting_with_its_steps_checkpoints_and_offset(engines, options):
    options.update(QUICK)
    run = create()

    done = until_state(run, runs.SELECTING)

    assert (done["step"], done["events_offset"]) == (QUICK["steps"], events_size(run))
    assert [(row["step"], row["path"]) for row in runs.checkpoints_of(run["id"])] == [
        (event["step"], event["path"]) for event in of_type(events_of(folder(run)), CHECKPOINT)
    ]
    assert steps_of(run) == [1, 2, 3]
    assert engines == {}


def test_a_run_goes_through_preparing_caching_and_training_on_the_way(engines, options):
    options.update(QUICK, caching_seconds=0.3)
    run = create()
    seen = []
    monitor.subscribe(lambda current, event: seen.append(current["state"]))

    until_state(run, runs.SELECTING)

    assert [state for index, state in enumerate(seen) if index == 0 or seen[index - 1] != state] == [
        runs.PREPARING, runs.CACHING, runs.TRAINING, runs.SELECTING,
    ]


def test_a_user_stop_interrupts_the_run_and_the_resumed_run_continues_from_its_saved_step(engines, options):
    options.update(steps=8, step_seconds=0.05)
    run = create()
    ticking(run, lambda current: current["step"] >= 2)

    assert runs.stop(user(OWNER), run["id"])[1]
    monitor.request_stop(run["id"])
    stopped = until_state(run, runs.INTERRUPTED)

    assert stopped["interrupted_by"] == runs.USER
    assert steps_of(stopped)[-1] == stopped["step"] < 8
    runs.resume(user(OWNER), run["id"])
    done = until_state(run, runs.SELECTING)
    launches = of_type(events_of(folder(run)), STARTED)
    assert done["step"] == 8
    assert [event["resumed_step"] for event in launches] == [None, stopped["step"]]
    assert steps_of(run) == list(range(1, 9))


def test_a_user_cancel_while_running_cancels_the_run(engines, options):
    options.update(LONG_RUN)
    run = create()
    ticking(run, lambda current: current["step"] >= 1)

    assert runs.cancel(user(OWNER), run["id"])[1]
    monitor.request_stop(run["id"])

    assert until_state(run, runs.CANCELLED)["intent"] is None


@pytest.mark.parametrize("phase", [CACHING_TEXT, CACHING_LATENTS])
def test_each_caching_phase_of_the_engine_shows_the_run_as_caching(trainers, phase):
    run = at(runs.PREPARING)
    write_events(run, started(), (PHASE, {"phase": phase}))

    monitor.follow(run, datetime.now(UTC))

    assert runs.find(run["id"])["state"] == runs.CACHING


@pytest.mark.parametrize("phase, state", [(TRAINING, runs.TRAINING), (SAMPLING, runs.CACHING), (EXPORTING, runs.CACHING)])
def test_a_later_phase_moves_the_run_only_when_it_has_a_state_of_its_own(trainers, phase, state):
    run = at(runs.CACHING)
    write_events(run, (PHASE, {"phase": phase}))

    monitor.follow(run, datetime.now(UTC))

    assert runs.find(run["id"])["state"] == state


def test_an_engine_that_fails_fails_the_run_with_its_class_and_the_fixed_message(engines, options):
    options.update(steps=5, fail_at=2)
    run = create()

    failed = until_state(run, runs.FAILED)

    assert (failed["error_code"], failed["error_message"], failed["step"]) == ("internal", monitor.ENGINE_FAILED, 1)
    assert failed["events_offset"] == events_size(run)


@pytest.mark.parametrize("error_class", SHOWN + HIDDEN)
def test_a_failure_shows_the_engine_message_only_for_the_classes_that_hold_no_server_detail(trainers, error_class):
    run = at(runs.TRAINING)
    write_events(run, error_event(error_class), finished(FAILED, 4))

    monitor.follow(run, datetime.now(UTC))

    failed = runs.find(run["id"])
    message = ENGINE_MESSAGE if error_class in SHOWN else monitor.ENGINE_FAILED
    assert (failed["state"], failed["error_code"], failed["error_message"], failed["step"]) == (
        runs.FAILED, error_class, message, 4,
    )


def test_a_failure_keeps_the_error_read_in_an_earlier_batch(trainers):
    run = at(runs.TRAINING)
    write_events(run, error_event(SHOWN[0]))
    monitor.follow(run, datetime.now(UTC))
    noted = runs.find(run["id"])
    write_events(run, finished(FAILED))

    monitor.follow(noted, datetime.now(UTC))

    assert (noted["state"], noted["error_code"]) == (runs.TRAINING, SHOWN[0])
    failed = runs.find(run["id"])
    assert (failed["state"], failed["error_code"], failed["error_message"]) == (runs.FAILED, SHOWN[0], ENGINE_MESSAGE)


def test_a_failure_without_any_error_is_an_internal_one(trainers):
    run = at(runs.TRAINING)
    write_events(run, finished(FAILED))

    monitor.follow(run, datetime.now(UTC))

    failed = runs.find(run["id"])
    assert (failed["state"], failed["error_code"], failed["error_message"]) == (runs.FAILED, "internal", monitor.ENGINE_FAILED)


def test_an_engine_that_crashes_after_starting_interrupts_the_run_by_the_engine(engines, options):
    options.update(steps=5, crash_at=3)
    run = create()

    interrupted = until_state(run, runs.INTERRUPTED)

    assert (interrupted["interrupted_by"], interrupted["step"]) == (runs.ENGINE, 2)
    assert engines == {}


def test_an_engine_that_dies_before_starting_fails_the_run(engines, options):
    options.update(die_before_start=True)
    run = create()

    failed = until_state(run, runs.FAILED)

    assert (failed["error_code"], failed["error_message"]) == monitor.ENGINE_START
    assert engines == {}


ASKED = {
    runs.CANCEL: (runs.cancel, (runs.CANCELLED, None)),
    runs.STOP: (runs.stop, (runs.INTERRUPTED, runs.USER)),
}


@pytest.mark.parametrize("intent", ASKED)
def test_an_engine_that_crashes_after_the_user_asked_to_end_the_run_ends_it_the_way_the_user_asked(engines, options, intent):
    options.update(steps=1000, step_seconds=0.02, crash_at=30, checkpoint_every=1000)
    run = create()
    ask, ending = ASKED[intent]
    ticking(run, lambda current: current["step"] >= 1)

    assert ask(user(OWNER), run["id"])[1]
    ended = until_state(run, runs.CANCELLED, runs.INTERRUPTED)

    assert of_type(events_of(folder(run)), FINISHED) == []
    assert (ended["state"], ended["interrupted_by"], ended["intent"]) == (*ending, None)


@pytest.mark.parametrize("intent", ASKED)
def test_a_run_nobody_tracks_ends_the_way_the_user_asked_and_is_not_queued_again(trainers, monkeypatch, intent):
    run = at(runs.TRAINING)
    ask, ending = ASKED[intent]
    assert ask(user(OWNER), run["id"])[1]
    heartbeat(run, STATE_TIME)
    launched = []
    monkeypatch.setattr(monitor, "launch", lambda taken: launched.append(taken["id"]))

    monitor.tick(STATE_TIME + JUST_STALE)

    ended = runs.find(run["id"])
    assert (ended["state"], ended["interrupted_by"], launched) == (*ending, [])


def test_a_cancel_that_arrives_while_the_end_of_the_engine_is_being_stored_still_cancels_the_run(trainers, monkeypatch):
    run = at(runs.TRAINING)
    assert runs.stop(user(OWNER), run["id"])[1]
    write_events(run, finished(STOPPED, 2))
    absorb = runs.absorb
    late = monitor.threading.Thread(target=runs.cancel, args=(user(OWNER), run["id"]))

    def absorb_after_a_cancel(*args, **changes):
        late.start()
        late.join(0.3)
        return absorb(*args, **changes)

    monkeypatch.setattr(runs, "absorb", absorb_after_a_cancel)

    monitor.follow(run, datetime.now(UTC))
    late.join(LONG_GRACE)

    assert runs.find(run["id"])["state"] == runs.CANCELLED


def complete_events(tmp_path, reaper):
    scratch = configure(tmp_path / "scratch", steps=4, step_seconds=0.01)
    engine = launcher.start(scratch, module=FAKE_MODULE, python_path=FAKE_PATH, cwd=tmp_path)
    reaper.track(engine.process, scratch)
    assert launcher.wait(engine, LONG_GRACE)
    return (scratch / EVENTS_FILE).read_bytes()


def comparable(run):
    current = runs.find(run["id"])
    rows = [(row["step"], row["path"]) for row in runs.checkpoints_of(run["id"])]
    return {key: value for key, value in current.items() if key not in VOLATILE}, rows


def test_a_monitor_restart_between_two_reads_loses_no_event_and_applies_none_twice(trainers, tmp_path, reaper, monkeypatch):
    content = complete_events(tmp_path, reaper)
    whole, split = at(runs.PREPARING), at(runs.PREPARING)
    folder(whole).mkdir(parents=True)
    (folder(whole) / EVENTS_FILE).write_bytes(content)
    monitor.follow(whole, datetime.now(UTC))
    cut = content.index(b'"type": "progress"', len(content) // 2)
    folder(split).mkdir(parents=True)
    (folder(split) / EVENTS_FILE).write_bytes(content[:cut])

    monkeypatch.setattr(monitor, "ENGINES", {})
    monitor.follow(runs.find(split["id"]), datetime.now(UTC))
    half = runs.find(split["id"])
    monkeypatch.setattr(monitor, "ENGINES", {})
    (folder(split) / EVENTS_FILE).write_bytes(content)
    monitor.follow(half, datetime.now(UTC))

    assert half["state"] == runs.TRAINING and 0 < half["events_offset"] < cut
    assert runs.find(whole["id"])["state"] == runs.SELECTING
    assert comparable(split) == comparable(whole)


def heartbeat(run, moment):
    folder(run).mkdir(parents=True, exist_ok=True)
    stamp = moment.isoformat(timespec="milliseconds").removesuffix("+00:00") + "Z"
    (folder(run) / STATE_FILE).write_text(
        f'{{"pid": 1, "phase": "{TRAINING}", "step": 3, "updated_at": "{stamp}"}}', encoding=ENCODING,
    )
    assert read_state(folder(run))["updated_at"] == stamp


@pytest.mark.parametrize("age, state", [(JUST_FRESH, runs.TRAINING), (JUST_STALE, runs.INTERRUPTED)])
def test_a_run_nobody_tracks_is_interrupted_by_the_server_once_its_heartbeat_is_older_than_the_limit(trainers, age, state):
    run = at(runs.TRAINING)
    heartbeat(run, STATE_TIME)

    monitor.follow(run, STATE_TIME + age)

    current = runs.find(run["id"])
    assert (current["state"], current["interrupted_by"]) == (state, runs.SERVER if state == runs.INTERRUPTED else None)


@pytest.mark.parametrize("age, state", [(JUST_FRESH, runs.TRAINING), (JUST_STALE, runs.INTERRUPTED)])
def test_without_a_state_file_the_last_update_of_the_run_is_its_heartbeat(trainers, age, state):
    run = at(runs.TRAINING)
    updated = datetime.strptime(run["updated_at"], runs.TIMESTAMP_FORMAT).replace(tzinfo=UTC)

    monitor.follow(run, updated + age)

    assert runs.find(run["id"])["state"] == state


def test_a_heartbeat_too_old_still_lets_a_last_finished_event_through(trainers):
    run = at(runs.TRAINING)
    heartbeat(run, STATE_TIME)
    write_events(run, finished(YIELDED, 6))

    monitor.follow(run, STATE_TIME + JUST_STALE)

    assert (runs.find(run["id"])["state"], runs.find(run["id"])["step"]) == (runs.YIELDED, 6)


def test_an_events_file_with_a_broken_line_fails_the_run_kills_the_engine_and_is_not_read_again(engines, options):
    options.update(steps=5, hang_at=2)
    run = create()
    ticking(run, lambda current: current["step"] == 1)
    engine = engines[run["id"]].engine
    with open(folder(run) / EVENTS_FILE, "ab") as handle:
        handle.write(b"{not json\n")

    failed = until_state(run, runs.FAILED)
    monitor.follow(failed, datetime.now(UTC))

    assert (failed["error_code"], failed["error_message"]) == (monitor.ENGINE_PROTOCOL, monitor.ENGINE_FAILED)
    assert failed["events_offset"] == events_size(run)
    assert runs.find(run["id"]) == failed
    assert not launcher.alive(engine)
    assert engines == {}


def test_a_batch_the_state_machine_refuses_fails_the_run_and_is_not_read_again(trainers):
    run = at(runs.PREPARING)
    write_events(run, started(), (PROGRESS, {"step": 1}), (PHASE, {"phase": TRAINING}))

    monitor.follow(run, datetime.now(UTC))

    failed = runs.find(run["id"])
    assert (failed["state"], failed["error_code"], failed["step"]) == (runs.FAILED, monitor.ENGINE_PROTOCOL, 0)
    assert failed["events_offset"] == events_size(run)


@pytest.mark.parametrize("event", [
    (PROGRESS, {}), (CHECKPOINT, {"step": 1}), (ERROR, {"message": "no class"}), (FINISHED, {"status": DONE}),
    (FINISHED, {"status": "unheard_of", "step": 1}), (PHASE, {}),
])
def test_an_event_without_its_fields_fails_the_run_and_is_not_read_again(trainers, event):
    run = at(runs.TRAINING)
    write_events(run, (PROGRESS, {"step": 3}), event)

    monitor.follow(run, datetime.now(UTC))
    failed = runs.find(run["id"])
    monitor.follow(failed, datetime.now(UTC))

    assert (failed["state"], failed["error_code"], failed["error_message"], failed["step"]) == (
        runs.FAILED, monitor.ENGINE_PROTOCOL, monitor.ENGINE_FAILED, 0,
    )
    assert failed["events_offset"] == events_size(run)
    assert runs.find(run["id"]) == failed


def test_an_end_written_just_before_the_engine_exits_wins_over_its_death(engines, options, monkeypatch):
    options.update(steps=5, hang_at=2)
    run = create()
    ticking(run, lambda current: current["step"] == 1)
    alive = launcher.alive

    def dies_after_its_last_word(engine):
        monkeypatch.setattr(launcher, "alive", alive)
        write_events(run, finished(DONE, 5))
        launcher.kill(engine)
        return alive(engine)

    monkeypatch.setattr(launcher, "alive", dies_after_its_last_word)

    monitor.tick()

    assert (runs.find(run["id"])["state"], runs.find(run["id"])["step"]) == (runs.SELECTING, 5)


def test_a_stop_left_by_an_earlier_engine_is_removed_at_launch(engines, options):
    options.update(QUICK)
    run = create()
    control = folder(run) / CONTROL_DIR
    control.mkdir(parents=True)
    (control / STOP).touch()

    done = until_state(run, runs.SELECTING)

    assert len(of_type(events_of(folder(run)), STARTED)) == 1
    assert [event["status"] for event in of_type(events_of(folder(run)), FINISHED)] == [DONE]
    assert done["step"] == QUICK["steps"]


def test_a_stop_asked_between_the_take_and_the_start_reaches_the_engine(engines, options, monkeypatch):
    options.update(LONG_RUN)
    run = create()
    write = run_config.write

    def write_then_stop(taken, run_dir):
        write(taken, run_dir)
        assert runs.stop(user(OWNER), taken["id"])[1]
        monitor.request_stop(taken["id"])

    monkeypatch.setattr(run_config, "write", write_then_stop)

    stopped = until_state(run, runs.INTERRUPTED)

    assert (stopped["interrupted_by"], stopped["step"]) == (runs.USER, 0)


def test_a_second_run_starts_only_once_the_first_left_the_active_states(engines, options):
    options.update(steps=3, step_seconds=0.05)
    first, second = create(), create()
    launched = []
    monitor.subscribe(lambda current, event: event is None and launched.append((current["id"], runs.find(first["id"])["state"])))

    until_state(second, runs.SELECTING)

    assert launched == [(first["id"], runs.PREPARING), (second["id"], runs.SELECTING)]


def test_reconcile_adopts_an_engine_that_kept_running_and_follows_it_to_the_end(engines, reaper):
    create()
    run = queue.take()
    run_dir = configure(folder(run), steps=10, step_seconds=0.1)
    engine = launcher.start(run_dir)
    wait_until(lambda: read_state(run_dir))

    monitor.reconcile()

    assert engines[run["id"]].engine.pid == interpreter_of(engine)
    assert engines[run["id"]].started
    done = until_state(run, runs.SELECTING)
    assert (done["step"], steps_of(done)) == (10, list(range(1, 11)))
    assert len(of_type(events_of(run_dir), STARTED)) == 1


def test_an_adopted_engine_that_crashes_interrupts_the_run_as_a_started_engine_does(engines, options, monkeypatch):
    options.update(steps=1000, step_seconds=0.02, crash_at=40, checkpoint_every=1000)
    run = create()
    ticking(run, lambda current: current["step"] >= 2)
    monkeypatch.setattr(monitor, "ENGINES", {})

    monitor.reconcile()
    ended = until_state(run, runs.INTERRUPTED, runs.FAILED)

    assert (ended["state"], ended["interrupted_by"]) == (runs.INTERRUPTED, runs.ENGINE)


def test_reconcile_requeues_only_the_runs_the_server_or_a_generation_interrupted(trainers, monkeypatch):
    interrupted = {
        interrupter: runs.transition(at(runs.PREPARING)["id"], runs.INTERRUPTED, interrupted_by=interrupter)
        for interrupter in (runs.SERVER, runs.GENERATION, runs.USER, runs.ENGINE, runs.GPU)
    }
    launched = []
    monkeypatch.setattr(monitor, "launch", lambda run: launched.append(run["id"]))

    monitor.reconcile()

    assert launched == [interrupted[runs.SERVER]["id"]]
    assert [runs.find(run["id"])["state"] for run in interrupted.values()] == [
        runs.PREPARING, runs.QUEUED, runs.INTERRUPTED, runs.INTERRUPTED, runs.INTERRUPTED,
    ]


def test_no_run_starts_while_a_generation_runs_and_the_first_starts_once_the_card_stayed_free_for_the_delay(
    trainers, card, monkeypatch,  # noqa: F811
):
    run = create()
    launched = []
    monkeypatch.setattr(monitor, "launch", lambda taken: launched.append(taken["id"]))
    card.generating = True

    monitor.tick(STATE_TIME)
    card.generating = False
    monitor.tick(STATE_TIME + timedelta(seconds=29))
    waiting = (runs.find(run["id"])["state"], list(launched))
    monitor.tick(STATE_TIME + timedelta(seconds=30))

    assert waiting == (runs.QUEUED, [])
    assert launched == [run["id"]]


def test_the_models_of_the_server_are_unloaded_and_the_free_memory_read_before_an_engine_starts(engines, options, card):  # noqa: F811
    options.update(QUICK)
    run = create()
    started_after = []
    monitor.subscribe(lambda current, event: event is None and started_after.append(list(card.calls)))

    until_state(run, runs.SELECTING)

    assert started_after == [[INVALIDATE, READ]]


def test_a_run_the_card_has_no_room_for_is_interrupted_with_the_memory_read_and_no_engine_starts(engines, card, monkeypatch):  # noqa: F811
    first, second = create(), create()
    card.free_gb = 4.0
    monkeypatch.setattr(launcher, "start", lambda run_dir: pytest.fail("an engine was started"))

    monitor.tick()
    after_one = [runs.find(run["id"])["state"] for run in (first, second)]
    monitor.tick()

    refused = runs.find(first["id"])
    assert after_one == [runs.INTERRUPTED, runs.QUEUED]
    assert (refused["interrupted_by"], refused["error_code"]) == (runs.GPU, "not_enough_vram")
    assert "4096" in refused["error_message"]
    assert runs.find(second["id"])["state"] == runs.INTERRUPTED
    assert engines == {}


def test_a_run_refused_for_the_card_starts_once_its_user_resumes_it_with_room_on_the_card(engines, options, card):  # noqa: F811
    options.update(QUICK)
    run = create()
    card.free_gb = 4.0
    monitor.tick()
    card.free_gb = 11.9

    runs.resume(user(OWNER), run["id"])
    done = until_state(run, runs.SELECTING)

    assert (done["error_code"], done["error_message"], done["interrupted_by"]) == (None, None, None)


def test_a_run_asked_to_release_the_card_saves_and_leaves_and_is_then_paused(engines, options):
    options.update(steps=1000, step_seconds=0.02, checkpoint_every=1000)
    run = create()
    ticking(run, lambda current: current["step"] >= 2)

    busy = monitor.release(True)
    wait_until(lambda: not monitor.release(True))

    paused = runs.find(run["id"])
    assert busy is True
    assert paused["state"] == runs.YIELDED
    assert [event["status"] for event in of_type(events_of(folder(run)), FINISHED)] == [YIELDED]
    assert steps_of(paused)[-1] == paused["step"]
    assert engines == {}


def test_a_run_that_is_only_watched_keeps_the_card_and_is_not_asked_to_leave(engines, options):
    options.update(steps=40, step_seconds=0.02, checkpoint_every=1000)
    run = create()
    ticking(run, lambda current: current["step"] >= 2)

    busy = monitor.release(False)
    wait_until(lambda: not monitor.release(False))

    assert busy is True
    assert runs.find(run["id"])["state"] == runs.SELECTING
    assert not (folder(run) / CONTROL_DIR / YIELD).exists()


def test_a_paused_run_takes_the_card_again_and_ends_with_every_step(engines, options):
    options.update(steps=12, step_seconds=0.02, checkpoint_every=1000)
    run = create()
    ticking(run, lambda current: current["step"] >= 2)
    wait_until(lambda: not monitor.release(True))
    paused = runs.find(run["id"])

    done = until_state(run, runs.SELECTING)

    launches = of_type(events_of(folder(run)), STARTED)
    assert paused["state"] == runs.YIELDED and 2 <= paused["step"] < 12
    assert [event["resumed_step"] for event in launches] == [None, paused["step"]]
    assert done["step"] == 12


def test_evicting_kills_an_engine_that_keeps_the_card_and_the_run_is_queued_again_at_its_place(engines, options):
    options.update(LONG_RUN, children=1, ignore_commands=True)
    run = create()
    later = create()
    ticking(run, lambda current: current["step"] >= 1)
    engine = engines[run["id"]].engine

    monitor.evict(runs.GENERATION)
    evicted = runs.find(run["id"])
    options.update(steps=3, ignore_commands=False)
    monitor.tick()

    assert (evicted["state"], evicted["interrupted_by"]) == (runs.INTERRUPTED, runs.GENERATION)
    assert [pid for pid in [engine.pid, *recorded_children(folder(run))] if lingers(pid)] == []
    assert (runs.find(run["id"])["state"], runs.find(later["id"])["state"]) == (runs.PREPARING, runs.QUEUED)


@pytest.mark.parametrize("intent", ASKED)
def test_an_engine_that_ignores_what_its_user_asked_is_killed_after_a_minute_and_the_run_ends_as_asked(engines, options, intent):
    options.update(LONG_RUN, ignore_commands=True)
    run = create()
    ask, ending = ASKED[intent]
    ticking(run, lambda current: current["step"] >= 1)
    engine = engines[run["id"]].engine
    assert ask(user(OWNER), run["id"])[1]
    monitor.request_stop(run["id"])

    monitor.tick(STATE_TIME)
    monitor.tick(STATE_TIME + timedelta(seconds=60))
    patient = (runs.find(run["id"])["state"], launcher.alive(engine))
    monitor.tick(STATE_TIME + timedelta(seconds=61))

    ended = runs.find(run["id"])
    assert patient == (runs.TRAINING, True)
    assert (ended["state"], ended["interrupted_by"]) == ending
    assert not launcher.alive(engine)


def test_an_engine_nobody_asked_to_stop_is_never_killed_for_being_slow(engines, options):
    options.update(LONG_RUN)
    run = create()
    ticking(run, lambda current: current["step"] >= 1)

    monitor.tick(STATE_TIME)
    monitor.tick(STATE_TIME + timedelta(hours=5))

    assert runs.find(run["id"])["state"] == runs.TRAINING


def test_shutdown_stops_a_cooperative_engine_and_leaves_the_run_interrupted_by_the_server(engines, options):
    options.update(LONG_RUN, children=1)
    run = create()
    ticking(run, lambda current: current["step"] >= 1)
    engine = engines[run["id"]].engine

    monitor.shutdown(grace=LONG_GRACE)

    stopped = runs.find(run["id"])
    assert (stopped["state"], stopped["interrupted_by"]) == (runs.INTERRUPTED, runs.SERVER)
    assert of_type(events_of(folder(run)), FINISHED)[-1]["status"] == "stopped"
    assert stopped["events_offset"] == events_size(run)
    assert [pid for pid in [engine.pid, *recorded_children(folder(run))] if lingers(pid)] == []
    assert engines == {}


def test_shutdown_kills_an_engine_that_ignores_commands_after_the_grace(engines, options):
    options.update(LONG_RUN, children=1, ignore_commands=True)
    run = create()
    ticking(run, lambda current: current["step"] >= 1)
    engine = engines[run["id"]].engine

    monitor.shutdown(grace=SHORT_GRACE)

    stopped = runs.find(run["id"])
    assert (stopped["state"], stopped["interrupted_by"]) == (runs.INTERRUPTED, runs.SERVER)
    assert [pid for pid in [engine.pid, *recorded_children(folder(run))] if lingers(pid)] == []
    assert engines == {}


def test_shutdown_cancels_the_run_the_user_asked_to_cancel_when_its_engine_had_to_be_killed(engines, options):
    options.update(LONG_RUN, ignore_commands=True)
    run = create()
    ticking(run, lambda current: current["step"] >= 1)
    assert runs.cancel(user(OWNER), run["id"])[1]

    monitor.shutdown(grace=SHORT_GRACE)

    assert runs.find(run["id"])["state"] == runs.CANCELLED


def test_no_tick_runs_after_shutdown_until_the_next_reconcile(trainers, monkeypatch):
    run = create()
    launched = []
    monkeypatch.setattr(monitor, "launch", lambda taken: launched.append(taken["id"]))

    monitor.shutdown()
    monitor.tick()
    halted = runs.find(run["id"])["state"]
    monitor.reconcile()

    assert (halted, launched) == (runs.QUEUED, [run["id"]])


def test_subscribers_get_every_event_once_with_the_run_and_a_failing_one_is_logged(engines, options, caplog):
    options.update(QUICK)
    run = create()
    received = []

    def failing(current, event):
        raise RuntimeError("subscriber bug")

    monitor.subscribe(failing)
    monitor.subscribe(lambda current, event: received.append((current["id"], event)))
    with caplog.at_level(logging.ERROR, logger=LOGGER):
        until_state(run, runs.SELECTING)

    assert [event for _, event in received if event is not None] == events_of(folder(run))
    assert {run_id for run_id, _ in received} == {run["id"]}
    assert [event for _, event in received][0] is None
    assert any(record.exc_info and record.exc_info[0] is RuntimeError for record in caplog.records)


def test_an_unsubscribed_callback_gets_nothing_more(trainers):
    received = []

    def callback(current, event):
        received.append(event)

    monitor.subscribe(callback)
    monitor.publish({"id": "a"}, {"type": STARTED})
    monitor.unsubscribe(callback)
    monitor.publish({"id": "a"}, {"type": STARTED})

    assert received == [{"type": STARTED}]


TICK_AT = datetime(2026, 12, 21, 1, 0, tzinfo=UTC)


def test_a_tick_that_fails_on_one_run_still_follows_the_others_and_pumps_the_queue(trainers, monkeypatch, caplog):
    broken, healthy = at(runs.TRAINING), at(runs.TRAINING)
    followed, pumped = [], []

    def follow(run, now):
        if run["id"] == broken["id"]:
            raise RuntimeError("follow bug")
        followed.append(run["id"])

    monkeypatch.setattr(monitor, "follow", follow)
    monkeypatch.setattr(queue, "pump", lambda launch, now: pumped.append((launch, now)))
    with caplog.at_level(logging.ERROR, logger=LOGGER):
        monitor.tick(TICK_AT)

    assert (followed, pumped) == ([healthy["id"]], [(monitor.launch, TICK_AT)])
    assert [record.exc_info[0] for record in caplog.records if record.name == LOGGER] == [RuntimeError]


def test_watch_ticks_until_it_is_cancelled_and_survives_a_failing_tick(monkeypatch, caplog):
    calls = []

    def tick():
        calls.append(len(calls))
        if len(calls) == 2:
            raise RuntimeError("tick bug")

    async def main():
        task = asyncio.ensure_future(monitor.watch(interval=0.001))
        while len(calls) < 4:
            await asyncio.sleep(0.001)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    monkeypatch.setattr(monitor, "tick", tick)
    with caplog.at_level(logging.ERROR, logger=LOGGER):
        asyncio.run(main())

    assert len(calls) >= 4
    assert [record.exc_info[0] for record in caplog.records if record.name == LOGGER] == [RuntimeError]


def test_watch_waits_its_interval_between_two_ticks(monkeypatch):
    sleep = asyncio.sleep
    waits = []

    async def recorded(seconds):
        waits.append(seconds)
        await sleep(0)

    async def main():
        task = asyncio.ensure_future(monitor.watch(interval=7.5))
        while len(waits) < 3:
            await sleep(0.001)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    monkeypatch.setattr(monitor, "tick", lambda: None)
    monkeypatch.setattr(monitor.asyncio, "sleep", recorded)
    asyncio.run(main())

    assert set(waits) == {7.5}


def test_shutdown_cancels_the_watcher(trainers, monkeypatch):
    import src.plugin_api.hooks

    watcher = Future()

    def run_on_app_loop(coroutine):
        coroutine.close()
        return watcher

    monkeypatch.setattr(src.plugin_api.hooks, "run_on_app_loop", run_on_app_loop)
    monitor.start_watching()

    monitor.shutdown()

    assert watcher.cancelled()


def test_start_watching_schedules_one_watcher_and_stop_watching_cancels_it(monkeypatch):
    import src.plugin_api.hooks

    scheduled = []

    def run_on_app_loop(coroutine):
        coroutine.close()
        scheduled.append(Future())
        return scheduled[-1]

    monkeypatch.setattr(src.plugin_api.hooks, "run_on_app_loop", run_on_app_loop)

    monitor.start_watching()
    monitor.start_watching()
    monitor.stop_watching()

    assert len(scheduled) == 1 and scheduled[0].cancelled()
    monitor.start_watching()
    assert len(scheduled) == 2
    monitor.stop_watching()


def test_a_training_run_keeps_going_when_the_clock_moves_the_creation_time_of_its_engine(engines, options, monkeypatch):
    options.update(LONG_RUN)
    run = create()
    ticking(run, lambda current: current["step"] >= 1)
    engine = engines[run["id"]].engine
    read = launcher.psutil.Process.create_time
    monkeypatch.setattr(launcher.psutil.Process, "create_time", lambda process: read(process) + 3.0)

    monitor.tick()

    assert runs.find(run["id"])["state"] == runs.TRAINING
    assert launcher.alive(engine)


@pytest.mark.parametrize("intent", ASKED)
def test_an_engine_that_could_not_be_killed_is_logged(engines, options, monkeypatch, caplog, intent):
    options.update(LONG_RUN, ignore_commands=True)
    run = create()
    ask, _ = ASKED[intent]
    ticking(run, lambda current: current["step"] >= 1)
    engine = engines[run["id"]].engine
    assert ask(user(OWNER), run["id"])[1]
    monitor.request_stop(run["id"])
    real_kill = launcher.kill
    monkeypatch.setattr(launcher, "kill", lambda engine: False)

    with caplog.at_level(logging.WARNING, logger=LOGGER):
        monitor.tick(STATE_TIME)
        monitor.tick(STATE_TIME + timedelta(seconds=61))

    assert [record.getMessage() for record in caplog.records if record.name == LOGGER and record.levelno == logging.WARNING] == [
        f"The engine of run {run['id']} could not be killed"
    ]
    assert real_kill(engine)


def test_count_events_leave_a_caching_run_as_it_is_and_still_move_its_offset(trainers):
    run = at(runs.CACHING)
    write_events(run, (COUNT, {"phase": CACHING_TEXT, "done": 0, "total": 2}), (COUNT, {"phase": CACHING_TEXT, "done": 1, "total": 2}))

    monitor.follow(run, datetime.now(UTC))

    kept = runs.find(run["id"])
    assert (kept["state"], kept["error_code"], kept["events_offset"]) == (runs.CACHING, None, events_size(run))


def test_a_launch_writes_the_stored_config_and_keeps_a_command_sent_while_it_is_written(trainers, monkeypatch):
    run = create()
    written = []

    def write(taken, run_dir):
        written.append(taken["config"])
        monitor.command(run["id"], "periods", {"checkpoint_every": 7})

    monkeypatch.setattr(gpu_guard, "admit", lambda taken: None)
    monkeypatch.setattr(run_config, "write", write)
    monkeypatch.setattr(launcher, "start", lambda run_dir: None)

    monitor.launch({**run, "config": {"stale": True}})

    assert written == [run["config"]]
    assert Control(folder(run)).poll() == {"periods": {"checkpoint_every": 7}}


def test_a_command_reaches_the_control_folder_of_the_run_with_its_payload(trainers):
    run = create()

    monitor.command(run["id"], "sample", {"prompt": "zxq"})
    monitor.command(run["id"], CHECKPOINT)

    assert Control(folder(run)).poll() == {CHECKPOINT: None, "sample": {"prompt": "zxq"}}
