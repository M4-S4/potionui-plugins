import subprocess
import time

import pytest

from engine import ENGINE_VERSION
from engine.protocol import (
    CACHING_LATENTS, CACHING_TEXT, CHECKPOINT, ERROR, EVENT_TYPES, FINISHED, PHASE, PHASES, PROGRESS, RELEASED, STARTED, STOP,
    TRAINING, WARNING, YIELD, Control, read_state,
)

from .fixtures import (
    WAIT_SECONDS,
    configure,
    events_of,
    fake_command,
    fake_env,
    lingers,
    of_type,
    reaping,
    recorded_children,
    wait_for_event,
    wait_until,
)
from .fixtures.fake_engine import (
    CHECKPOINTS_DIR,
    COMPLETE_FILE,
    CRASH_CODE,
    DEVICE,
    DONE,
    EARLY_CODE,
    FAILED,
    FAMILY,
    NOTHING_TO_SAVE,
    STOPPED,
    YIELDED,
    latest_complete,
    step_name,
)

LONG_RUN = {"steps": 1000, "step_seconds": 0.01, "checkpoint_every": 1000}
PROGRESS_FIELDS = {"type", "ts", "step", "total", "loss", "loss_ema", "lr", "it_s", "vram_peak_mb", "vram_reserved_mb", "eta_s"}


@pytest.fixture
def reaper():
    yield from reaping()


def run(run_dir):
    return subprocess.run(fake_command(run_dir), env=fake_env(), capture_output=True, text=True, timeout=WAIT_SECONDS, check=False)


def launch(reaper, run_dir):
    return reaper.track(subprocess.Popen(fake_command(run_dir), env=fake_env(), stdin=subprocess.DEVNULL), run_dir)


def types(events):
    return [event["type"] for event in events]


def steps(events, event_type):
    return [event["step"] for event in of_type(events, event_type)]


def test_a_full_run_starts_caches_trains_checkpoints_every_step_and_finishes_done(tmp_path):
    run_dir = configure(tmp_path / "01RUN")
    completed = run(run_dir)
    events = events_of(run_dir)

    assert completed.returncode == 0
    assert types(events) == [
        STARTED, PHASE, PHASE, PHASE,
        PROGRESS, CHECKPOINT, PROGRESS, CHECKPOINT, PROGRESS, CHECKPOINT,
        FINISHED,
    ]
    started = events[0]
    assert {key: started[key] for key in ("run_id", "family", "engine_version", "device", "resumed_step")} == {
        "run_id": "01RUN", "family": FAMILY, "engine_version": ENGINE_VERSION, "device": DEVICE, "resumed_step": None,
    }
    assert isinstance(started["pid"], int)
    assert [event["phase"] for event in of_type(events, PHASE)] == [CACHING_TEXT, CACHING_LATENTS, TRAINING]
    assert steps(events, PROGRESS) == [1, 2, 3]
    assert all(set(event) == PROGRESS_FIELDS for event in of_type(events, PROGRESS))
    assert all(event["vram_peak_mb"] is None and event["vram_reserved_mb"] is None for event in of_type(events, PROGRESS))
    assert [(event["step"], event["path"]) for event in of_type(events, CHECKPOINT)] == [
        (step, f"{CHECKPOINTS_DIR}/{step_name(step)}") for step in (1, 2, 3)
    ]
    assert all((run_dir / event["path"] / COMPLETE_FILE).is_file() for event in of_type(events, CHECKPOINT))
    assert (events[-1]["status"], events[-1]["step"]) == (DONE, 3)


def test_the_heartbeat_ends_on_the_last_phase_and_step_of_the_engine_process(tmp_path):
    run_dir = configure(tmp_path / "run")
    run(run_dir)
    state = read_state(run_dir)

    assert (state["pid"], state["phase"], state["step"]) == (events_of(run_dir)[0]["pid"], TRAINING, 3)
    assert state["updated_at"].endswith("Z")


def test_checkpoints_follow_the_interval_and_the_last_step(tmp_path):
    run_dir = configure(tmp_path / "run", steps=5, checkpoint_every=2)
    run(run_dir)

    assert steps(events_of(run_dir), CHECKPOINT) == [2, 4, 5]
    assert latest_complete(run_dir) == 5


def test_a_stop_request_saves_the_current_step_and_finishes_stopped(tmp_path, reaper):
    run_dir = configure(tmp_path / "run", **LONG_RUN)
    engine = launch(reaper, run_dir)
    wait_for_event(run_dir, PROGRESS)
    Control(run_dir).request(STOP)
    engine.wait(WAIT_SECONDS)
    events = events_of(run_dir)
    stopped_at = events[-1]["step"]

    assert engine.returncode == 0
    assert types(events)[-2:] == [CHECKPOINT, FINISHED]
    assert events[-1]["status"] == STOPPED
    assert events[-2]["step"] == stopped_at == steps(events, PROGRESS)[-1]
    assert stopped_at < LONG_RUN["steps"]


def test_a_yielded_run_releases_and_resumes_after_the_saved_step_without_repeating_one(tmp_path, reaper):
    run_dir = configure(tmp_path / "run", **LONG_RUN)
    engine = launch(reaper, run_dir)
    wait_for_event(run_dir, PROGRESS)
    Control(run_dir).request(YIELD)
    engine.wait(WAIT_SECONDS)
    first = events_of(run_dir)
    yielded_at = first[-1]["step"]
    configure(run_dir, **{**LONG_RUN, "step_seconds": 0})
    completed = run(run_dir)
    second = events_of(run_dir)[len(first):]

    assert types(first)[-3:] == [CHECKPOINT, RELEASED, FINISHED]
    assert first[-1]["status"] == YIELDED
    assert completed.returncode == 0
    assert second[0]["resumed_step"] == yielded_at
    assert steps(first, PROGRESS) + steps(second, PROGRESS) == list(range(1, LONG_RUN["steps"] + 1))
    assert (second[-1]["status"], second[-1]["step"]) == (DONE, LONG_RUN["steps"])


def test_a_run_resumed_at_its_last_step_finishes_done_at_once(tmp_path):
    run_dir = configure(tmp_path / "run")
    run(run_dir)
    first = events_of(run_dir)
    run(run_dir)
    second = events_of(run_dir)[len(first):]

    assert types(second) == [STARTED, FINISHED]
    assert second[0]["resumed_step"] == 3
    assert (second[-1]["status"], second[-1]["step"]) == (DONE, 3)


def test_a_checkpoint_request_warns_when_nothing_is_new_and_saves_when_a_step_is_new(tmp_path, reaper):
    run_dir = configure(tmp_path / "run", **LONG_RUN)
    Control(run_dir).request(CHECKPOINT)
    engine = launch(reaper, run_dir)
    warning = wait_for_event(run_dir, WARNING)
    wait_for_event(run_dir, PROGRESS)
    Control(run_dir).request(CHECKPOINT)
    saved = wait_for_event(run_dir, CHECKPOINT)
    Control(run_dir).request(STOP)
    engine.wait(WAIT_SECONDS)

    assert warning["message"] == NOTHING_TO_SAVE
    assert 0 < saved["step"] < LONG_RUN["steps"]


def test_an_engine_that_ignores_commands_runs_to_the_end_despite_a_stop_request(tmp_path):
    run_dir = configure(tmp_path / "run", ignore_commands=True)
    Control(run_dir).request(STOP)
    completed = run(run_dir)

    assert completed.returncode == 0
    assert events_of(run_dir)[-1]["status"] == DONE


def test_a_failure_at_a_step_emits_an_internal_error_then_finished_failed_with_exit_code_1(tmp_path):
    run_dir = configure(tmp_path / "run", steps=5, fail_at=3)
    completed = run(run_dir)
    events = events_of(run_dir)

    assert completed.returncode == 1
    assert types(events)[-2:] == [ERROR, FINISHED]
    assert events[-2]["class"] == "internal"
    assert (events[-1]["status"], events[-1]["step"]) == (FAILED, 2)
    assert steps(events, PROGRESS) == [1, 2]


def test_a_crash_at_a_step_exits_with_code_3_and_no_finished_event(tmp_path):
    run_dir = configure(tmp_path / "run", steps=5, crash_at=3)
    completed = run(run_dir)
    events = events_of(run_dir)

    assert completed.returncode == CRASH_CODE == 3
    assert of_type(events, FINISHED) == []
    assert steps(events, PROGRESS) == [1, 2]


def test_an_engine_that_dies_before_start_writes_to_stderr_and_exits_2_with_no_event_or_heartbeat(tmp_path):
    run_dir = configure(tmp_path / "run", die_before_start=True)
    completed = run(run_dir)

    assert completed.returncode == EARLY_CODE == 2
    assert completed.stderr.strip()
    assert events_of(run_dir) == []
    assert read_state(run_dir) is None


def test_a_hanging_engine_keeps_beating_without_progress(tmp_path, reaper):
    run_dir = configure(tmp_path / "run", steps=5, hang_at=2)
    launch(reaper, run_dir)
    wait_for_event(run_dir, PROGRESS, step=1)
    first = wait_until(lambda: read_state(run_dir))["updated_at"]
    later = wait_until(lambda: read_state(run_dir)["updated_at"] != first and read_state(run_dir))

    assert later["step"] == 1
    assert steps(events_of(run_dir), PROGRESS) == [1]


def test_children_are_recorded_running_and_ended_when_the_run_finishes(tmp_path, reaper):
    run_dir = configure(tmp_path / "run", steps=5, children=2, hang_at=2)
    engine = launch(reaper, run_dir)
    children = recorded_children(run_dir)
    running = [lingers(pid) for pid in children]
    finished = configure(tmp_path / "finish", steps=2, children=2)
    completed = run(finished)
    reaper.track(run_dir=finished)
    finished_children = recorded_children(finished)
    engine.kill()

    assert len(children) == 2 and all(running)
    assert completed.returncode == 0
    assert not any(lingers(pid) for pid in finished_children)


def test_a_caching_delay_keeps_the_engine_in_its_caching_phases(tmp_path):
    run_dir = configure(tmp_path / "run", caching_seconds=0.3)
    started = time.monotonic()
    run(run_dir)

    assert time.monotonic() - started >= 0.6
    assert events_of(run_dir)[-1]["status"] == DONE


def test_every_event_type_and_phase_the_fake_emits_belongs_to_the_protocol(tmp_path, reaper):
    yielded = configure(tmp_path / "yielded", **LONG_RUN)
    Control(yielded).request(CHECKPOINT)
    engine = launch(reaper, yielded)
    wait_for_event(yielded, PROGRESS)
    Control(yielded).request(YIELD)
    engine.wait(WAIT_SECONDS)
    failed = configure(tmp_path / "failed", fail_at=2)
    run(failed)
    events = events_of(yielded) + events_of(failed)

    assert {RELEASED, WARNING, ERROR} <= set(types(events)) <= set(EVENT_TYPES)
    assert {event["phase"] for event in of_type(events, PHASE)} <= set(PHASES)
    assert {read_state(yielded)["phase"], read_state(failed)["phase"]} <= set(PHASES)


def test_the_fake_copies_of_engine_names_equal_the_engine_ones(tmp_path):
    pytest.importorskip("torch")
    from engine import checkpoint, loop

    from .fixtures import fake_engine

    for step in (3, 7):
        (tmp_path / checkpoint.CHECKPOINTS_DIR / checkpoint.step_name(step)).mkdir(parents=True)
    (tmp_path / checkpoint.CHECKPOINTS_DIR / checkpoint.step_name(3) / checkpoint.COMPLETE_FILE).touch()

    assert (fake_engine.CHECKPOINTS_DIR, fake_engine.COMPLETE_FILE) == (checkpoint.CHECKPOINTS_DIR, checkpoint.COMPLETE_FILE)
    assert fake_engine.step_name(12) == checkpoint.step_name(12)
    assert fake_engine.latest_complete(tmp_path) == checkpoint.latest_complete(tmp_path)[0] == 3
    assert fake_engine.NOTHING_TO_SAVE == loop.NOTHING_TO_SAVE

