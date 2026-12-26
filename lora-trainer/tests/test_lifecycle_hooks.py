import json
import logging
import time
from concurrent.futures import Future
from datetime import UTC, datetime, timedelta

import pytest
from backend import PLUGIN_ID, launcher, live_scores, monitor, paths, queue, renders, runs, tables
from engine.protocol import CHECKPOINT, ENCODING, STARTED, STATE_FILE, read_state
from hooks import lifecycle_hooks
from src.plugin_api import HookContext

from .dataset_support import OWNER
from .fixtures import events_of, of_type
from .run_support import create, user
from .test_monitor import card, engines, folder, fresh_state, options, reaper, ticking, until_state  # noqa: F401
from .test_tables import _table_names

OTHER_PLUGIN = "other-plugin"
LONG_AGO = timedelta(minutes=5)


@pytest.fixture(autouse=True)
def no_subscriber(monkeypatch):
    monkeypatch.setattr(monitor, "SUBSCRIBERS", [])


def _context(subject=PLUGIN_ID, hook="plugin.lifecycle.boot"):
    return HookContext(hook_name=hook, plugin_id=PLUGIN_ID, data={"plugin_id": subject})


def _broken():
    raise OSError("read-only file system")


def test_on_boot_creates_the_folders_and_the_tables(roots, plugin_db):
    context = _context()

    assert lifecycle_hooks.on_boot(context) is context
    assert roots.datasets.is_dir()
    assert roots.runs.is_dir()
    assert _table_names(plugin_db) == set(tables.TABLE_NAMES)


def test_a_second_boot_keeps_everything_in_place(roots, plugin_db):
    lifecycle_hooks.on_boot(_context())
    (roots.runs / "kept").mkdir()

    lifecycle_hooks.on_boot(_context())

    assert (roots.runs / "kept").is_dir()
    assert _table_names(plugin_db) == set(tables.TABLE_NAMES)


def test_a_folder_failure_is_logged_and_the_tables_are_still_created(monkeypatch, plugin_db, caplog):
    monkeypatch.setattr(paths, "roots", _broken)
    context = _context()

    with caplog.at_level(logging.ERROR):
        assert lifecycle_hooks.on_boot(context) is context

    assert [record.exc_info[0] for record in caplog.records] == [OSError]
    assert _table_names(plugin_db) == set(tables.TABLE_NAMES)


def test_a_table_failure_is_logged_and_the_folders_are_still_created(monkeypatch, roots, caplog):
    monkeypatch.setattr(tables, "create_tables", _broken)
    context = _context()

    with caplog.at_level(logging.ERROR):
        assert lifecycle_hooks.on_boot(context) is context

    assert [record.exc_info[0] for record in caplog.records] == [OSError]
    assert roots.datasets.is_dir()
    assert roots.runs.is_dir()


class Calls:
    def __init__(self, monkeypatch, *names, failing=()):
        self.made = []
        for name in names:
            monkeypatch.setattr(monitor, name, self.recorder(name, name in failing))

    def recorder(self, name, failing):
        def record(*args, **kwargs):
            self.made.append(name)
            if failing:
                raise OSError(name)

        return record


def test_on_ready_reconciles_the_runs_then_starts_watching(monkeypatch):
    calls = Calls(monkeypatch, "reconcile", "start_watching")
    context = _context(hook="plugin.lifecycle.ready")

    assert lifecycle_hooks.on_ready(context) is context
    assert calls.made == ["reconcile", "start_watching"]
    assert monitor.SUBSCRIBERS == [live_scores.on_event]


def test_a_failing_reconcile_is_logged_and_the_watcher_still_starts(monkeypatch, caplog):
    calls = Calls(monkeypatch, "reconcile", "start_watching", failing=("reconcile",))
    context = _context(hook="plugin.lifecycle.ready")

    with caplog.at_level(logging.ERROR):
        assert lifecycle_hooks.on_ready(context) is context

    assert calls.made == ["reconcile", "start_watching"]
    assert [record.exc_info[0] for record in caplog.records] == [OSError]


def test_on_disable_shuts_the_monitor_down_when_this_plugin_is_disabled(monkeypatch):
    calls = Calls(monkeypatch, "shutdown")
    context = _context(hook="plugin.lifecycle.disable")

    assert lifecycle_hooks.on_disable(context) is context
    assert calls.made == ["shutdown"]


def test_on_disable_also_stops_a_sample_render(monkeypatch):
    calls = Calls(monkeypatch, "shutdown")
    monkeypatch.setattr(renders, "shutdown", lambda: calls.made.append("render shutdown"))

    lifecycle_hooks.on_disable(_context(hook="plugin.lifecycle.disable"))

    assert calls.made == ["shutdown", "render shutdown"]


def test_on_disable_ignores_another_plugin_being_disabled(monkeypatch):
    calls = Calls(monkeypatch, "shutdown")
    context = _context(OTHER_PLUGIN, "plugin.lifecycle.disable")

    assert lifecycle_hooks.on_disable(context) is context
    assert calls.made == []


def test_a_failing_shutdown_is_logged_and_not_raised(monkeypatch, caplog):
    Calls(monkeypatch, "shutdown", failing=("shutdown",))
    context = _context(hook="plugin.lifecycle.disable")

    with caplog.at_level(logging.ERROR):
        assert lifecycle_hooks.on_disable(context) is context

    assert [record.exc_info[0] for record in caplog.records] == [OSError]


@pytest.fixture
def app_loop(monkeypatch):
    import src.plugin_api.hooks

    def run_on_app_loop(coroutine):
        coroutine.close()
        return Future()

    monkeypatch.setattr(src.plugin_api.hooks, "run_on_app_loop", run_on_app_loop)


def age_heartbeat(run_dir):
    state = read_state(run_dir)
    stamp = (datetime.now(UTC) - LONG_AGO).isoformat(timespec="milliseconds").removesuffix("+00:00") + "Z"
    (run_dir / STATE_FILE).write_text(json.dumps({**state, "updated_at": stamp}), encoding=ENCODING)


def test_after_a_restart_a_run_left_training_by_a_dead_engine_resumes_from_its_last_checkpoint(engines, options, app_loop):  # noqa: F811
    options.update(steps=6, step_seconds=0.05)
    run = create()
    ticking(run, lambda current: current["step"] >= 2 and current["state"] == runs.TRAINING)
    launcher.kill(engines.pop(run["id"]).engine)
    saved_before = of_type(events_of(folder(run)), CHECKPOINT)[-1]["step"]
    age_heartbeat(folder(run))
    states = []
    monitor.subscribe(lambda current, event: event is None and states.append(current["state"]))

    lifecycle_hooks.on_ready(_context(hook="plugin.lifecycle.ready"))

    done = until_state(run, runs.SELECTING)
    events = events_of(folder(run))
    saved = [event["step"] for event in of_type(events, CHECKPOINT)]
    assert states[:3] == [runs.INTERRUPTED, runs.QUEUED, runs.PREPARING]
    assert [event["resumed_step"] for event in of_type(events, STARTED)] == [None, saved_before]
    assert done["step"] == 6
    assert saved == sorted(set(saved)) and saved[-1] == 6


def test_disable_stops_the_running_engine_within_the_grace_and_leaves_the_run_resumable(engines, options):  # noqa: F811
    options.update(steps=1000, step_seconds=0.01, checkpoint_every=1000)
    run = create()
    ticking(run, lambda current: current["step"] >= 1)
    engine = engines[run["id"]].engine
    began = time.monotonic()

    lifecycle_hooks.on_disable(_context(hook="plugin.lifecycle.disable"))

    assert time.monotonic() - began < monitor.STOP_GRACE
    assert not launcher.alive(engine)
    stopped = runs.find(run["id"])
    assert (stopped["state"], stopped["interrupted_by"]) == (runs.INTERRUPTED, runs.SERVER)
    assert runs.checkpoints_of(run["id"])[-1]["step"] == stopped["step"]
    assert runs.resume(user(OWNER), run["id"])["state"] == runs.QUEUED
    assert queue.position(run["id"]) == 0
