import json
import os
import subprocess
import sys
from pathlib import Path

import psutil
import pytest

from backend import launcher
from engine.protocol import ENCODING, FINISHED, PROGRESS, STATE_FILE, read_state

from .fixtures import (
    FAKE_MODULE,
    FAKE_PATH,
    PLUGIN_ROOT,
    POSIX,
    WAIT_SECONDS,
    configure,
    events_of,
    interpreter_of,
    lingers,
    reaping,
    recorded_children,
    wait_for_event,
    wait_until,
)
from .fixtures.fake_engine import CHILD_COMMAND, DONE, EARLY_CODE, EARLY_MESSAGE, STOPPED

LONG_RUN = {"steps": 1000, "step_seconds": 0.01, "checkpoint_every": 1000}
REPORT_FILE = "probe.json"
PROBE_MODULE = "probe"
ORIGIN_MODULES = ("which", "later", "served")
SHORT_GRACE = 0.3
CLOCK_STEP_SECONDS = 3.0
REAL_MODULE = "engine"
ALLOCATOR_VARIABLES = ("PYTORCH_CUDA_ALLOC_CONF", "PYTORCH_HIP_ALLOC_CONF", "PYTORCH_ALLOC_CONF")


@pytest.fixture
def reaper():
    yield from reaping()


def begin(reaper, run_dir):
    engine = launcher.start(run_dir, module=FAKE_MODULE, python_path=FAKE_PATH, cwd=run_dir.parent)
    reaper.track(engine.process, run_dir)
    return engine


def finished(engine):
    assert launcher.wait(engine, WAIT_SECONDS)
    return engine


def tree_left(engine, run_dir):
    return [pid for pid in [engine.pid, *recorded_children(run_dir)] if lingers(pid)]


def write_module(folder, name, body):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.py").write_text(body, encoding=ENCODING)


def test_an_engine_started_by_the_launcher_runs_to_finished_done_with_exit_code_0(tmp_path, reaper):
    run_dir = configure(tmp_path / "run")
    engine = finished(begin(reaper, run_dir))

    assert launcher.exit_code(engine) == 0
    assert (events_of(run_dir)[-1]["type"], events_of(run_dir)[-1]["status"]) == (FINISHED, DONE)
    assert events_of(run_dir)[0]["pid"] == interpreter_of(engine)


def test_the_engine_imports_from_the_given_path_entries_in_order_then_from_the_server_path(tmp_path, reaper, monkeypatch):
    first, second, server = (tmp_path / name for name in ("first", "second", "server"))
    for folder, names in ((first, ORIGIN_MODULES[:1]), (second, ORIGIN_MODULES[:2]), (server, ORIGIN_MODULES)):
        for name in names:
            write_module(folder, name, f"ORIGIN = {folder.name!r}\n")
    write_module(first, PROBE_MODULE, (
        "import importlib, json, sys\n"
        f"origins = {{name: importlib.import_module(name).ORIGIN for name in {ORIGIN_MODULES!r}}}\n"
        f"open(sys.argv[2] + '/{REPORT_FILE}', 'w').write(json.dumps(origins))\n"
    ))
    monkeypatch.setenv("PYTHONPATH", str(server))
    run_dir = tmp_path / "run"
    engine = launcher.start(run_dir, module=PROBE_MODULE, python_path=(first, second), cwd=tmp_path)
    reaper.track(engine.process)
    finished(engine)

    assert launcher.exit_code(engine) == 0
    assert json.loads((run_dir / REPORT_FILE).read_text(encoding=ENCODING)) == dict(zip(ORIGIN_MODULES, ("first", "second", "server")))


def test_the_default_command_runs_the_engine_module_from_the_core_folder_with_the_run_folder(tmp_path, reaper):
    stub, other = tmp_path / "stub", tmp_path / "other"
    other.mkdir()
    write_module(stub / REAL_MODULE, "__main__", (
        "import json, os, sys\n"
        f"report = {{'argv': sys.argv, 'cwd': os.getcwd(), 'path': sys.path[1:3]}}\n"
        f"open(sys.argv[2] + '/{REPORT_FILE}', 'w').write(json.dumps(report))\n"
    ))
    run_dir = tmp_path / "runs" / "01RUN"
    engine = launcher.start(run_dir, python_path=(stub, other))
    reaper.track(engine.process)
    finished(engine)
    report = json.loads((run_dir / REPORT_FILE).read_text(encoding=ENCODING))

    assert Path(report["argv"][0]) == stub / REAL_MODULE / "__main__.py"
    assert report["argv"][1:] == ["--run-dir", str(run_dir)]
    assert Path(report["cwd"]).resolve() == launcher.core_root().resolve()
    assert report["path"] == [str(stub), str(other)]


def test_extra_options_follow_the_run_folder_and_the_output_lands_in_the_given_folder(tmp_path, reaper):
    stub, output_dir = tmp_path / "stub", tmp_path / "renders" / "one"
    output_dir.mkdir(parents=True)
    write_module(stub / REAL_MODULE, "__main__", (
        "import json, sys\n"
        "print('engine says hello')\n"
        f"open(sys.argv[2] + '/{REPORT_FILE}', 'w').write(json.dumps(sys.argv[1:]))\n"
    ))
    run_dir = tmp_path / "runs" / "01RUN"
    engine = launcher.start(run_dir, python_path=(stub,), options=("--render", "checkpoints/merged"), output_dir=output_dir)
    reaper.track(engine.process)
    finished(engine)

    assert json.loads((run_dir / REPORT_FILE).read_text(encoding=ENCODING)) == ["--run-dir", str(run_dir), "--render", "checkpoints/merged"]
    assert "engine says hello" in (output_dir / launcher.OUTPUT_FILE).read_text(encoding=ENCODING)
    assert not (run_dir / launcher.OUTPUT_FILE).exists()


@pytest.mark.skipif(sys.platform == "win32", reason="expandable segments are not offered on Windows")
@pytest.mark.parametrize(("given", "expected"), [
    ({}, {"PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True"}),
    ({"PYTORCH_CUDA_ALLOC_CONF": "max_split_size_mb:64"}, {"PYTORCH_CUDA_ALLOC_CONF": "max_split_size_mb:64"}),
    ({"PYTORCH_ALLOC_CONF": "expandable_segments:False"}, {"PYTORCH_ALLOC_CONF": "expandable_segments:False"}),
])
def test_the_engine_grows_its_graphics_memory_in_expandable_segments_unless_the_server_chose_an_allocator(tmp_path, reaper, monkeypatch, given, expected):
    for name in ALLOCATOR_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    for name, value in given.items():
        monkeypatch.setenv(name, value)
    stub = tmp_path / "stub"
    write_module(stub / REAL_MODULE, "__main__", (
        "import json, os, sys\n"
        f"seen = {{name: os.environ[name] for name in {ALLOCATOR_VARIABLES!r} if name in os.environ}}\n"
        f"open(sys.argv[2] + '/{REPORT_FILE}', 'w').write(json.dumps(seen))\n"
    ))
    run_dir = tmp_path / "runs" / "01RUN"
    engine = launcher.start(run_dir, python_path=(stub,))
    reaper.track(engine.process)
    finished(engine)

    assert json.loads((run_dir / REPORT_FILE).read_text(encoding=ENCODING)) == expected


def test_a_start_that_cannot_launch_raises_os_error(tmp_path):
    with pytest.raises(OSError):
        launcher.start(tmp_path / "run", module=FAKE_MODULE, python_path=FAKE_PATH, cwd=tmp_path / "missing")


def test_the_output_of_an_engine_that_dies_before_start_lands_in_its_output_file_with_exit_code_2(tmp_path, reaper):
    run_dir = configure(tmp_path / "run", die_before_start=True)
    engine = finished(begin(reaper, run_dir))

    assert launcher.exit_code(engine) == EARLY_CODE
    assert EARLY_MESSAGE in (run_dir / launcher.OUTPUT_FILE).read_text(encoding=ENCODING)


def test_an_engine_is_alive_while_it_runs_and_not_after_it_ended(tmp_path, reaper):
    run_dir = configure(tmp_path / "run", **LONG_RUN)
    engine = begin(reaper, run_dir)
    wait_for_event(run_dir, PROGRESS)
    running = launcher.alive(engine), launcher.exit_code(engine)
    launcher.kill(engine)

    assert running == (True, None)
    assert not launcher.alive(engine)
    assert launcher.exit_code(engine) is not None


def test_wait_reports_false_while_the_engine_still_runs(tmp_path, reaper):
    run_dir = configure(tmp_path / "run", hang_at=1)
    engine = begin(reaper, run_dir)

    assert not launcher.wait(engine, SHORT_GRACE)
    assert launcher.alive(engine)


def test_kill_ends_an_engine_that_ignores_commands_and_both_its_children(tmp_path, reaper):
    run_dir = configure(tmp_path / "run", children=2, ignore_commands=True, hang_at=2)
    engine = begin(reaper, run_dir)
    assert len(recorded_children(run_dir)) == 2

    assert launcher.kill(engine)
    assert tree_left(engine, run_dir) == []
    assert not launcher.alive(engine)


@pytest.mark.skipif(not POSIX, reason="children whose engine died are found through the process group, which only POSIX has")
def test_kill_after_the_engine_crashed_ends_the_children_it_left_behind(tmp_path, reaper):
    run_dir = configure(tmp_path / "run", steps=5, children=2, crash_at=2)
    engine = finished(begin(reaper, run_dir))
    children = recorded_children(run_dir)
    assert all(lingers(pid) for pid in children)

    assert launcher.kill(engine)
    assert [pid for pid in children if lingers(pid)] == []


def test_kill_twice_reports_success_both_times(tmp_path, reaper):
    run_dir = configure(tmp_path / "run", children=1, hang_at=1)
    engine = begin(reaper, run_dir)
    recorded_children(run_dir)

    assert launcher.kill(engine)
    assert launcher.kill(engine)


def test_stop_lets_a_cooperative_engine_end_by_itself_as_stopped(tmp_path, reaper):
    run_dir = configure(tmp_path / "run", **LONG_RUN)
    engine = begin(reaper, run_dir)
    wait_for_event(run_dir, PROGRESS)

    assert launcher.stop(engine, run_dir, WAIT_SECONDS)
    assert (events_of(run_dir)[-1]["type"], events_of(run_dir)[-1]["status"]) == (FINISHED, STOPPED)
    assert launcher.exit_code(engine) == 0


def test_stop_on_an_engine_that_ignores_commands_kills_it_after_the_grace(tmp_path, reaper):
    run_dir = configure(tmp_path / "run", **LONG_RUN, children=1, ignore_commands=True)
    engine = begin(reaper, run_dir)
    wait_for_event(run_dir, PROGRESS)

    assert not launcher.stop(engine, run_dir, SHORT_GRACE)
    assert tree_left(engine, run_dir) == []


def test_adopt_finds_a_running_engine_from_its_state_file_and_can_kill_it(tmp_path, reaper):
    run_dir = configure(tmp_path / "run", hang_at=1)
    engine = begin(reaper, run_dir)
    wait_until(lambda: read_state(run_dir))
    adopted = launcher.adopt(run_dir)

    assert (adopted.pid, adopted.run_dir, adopted.process) == (interpreter_of(engine), engine.run_dir, None)
    assert launcher.alive(adopted)
    assert launcher.kill(adopted)
    assert not launcher.alive(adopted)
    assert not lingers(engine.pid)


def naming(run_dir):
    return [sys.executable, "-c", "pass", launcher.RUN_DIR_OPTION, str(run_dir)]


def shifted_clock(monkeypatch):
    read = psutil.Process.create_time
    monkeypatch.setattr(psutil.Process, "create_time", lambda process: read(process) + CLOCK_STEP_SECONDS)


def test_an_engine_the_server_started_stays_alive_and_killable_when_the_clock_moves_its_creation_time(tmp_path, reaper, monkeypatch):
    run_dir = configure(tmp_path / "run", hang_at=1)
    engine = begin(reaper, run_dir)
    wait_until(lambda: read_state(run_dir))
    shifted_clock(monkeypatch)

    assert launcher.alive(engine)
    assert launcher.kill(engine)
    assert not launcher.alive(engine)
    assert not lingers(engine.pid)


def test_an_adopted_engine_stays_alive_and_killable_when_the_clock_moves_its_creation_time(tmp_path, reaper, monkeypatch):
    run_dir = configure(tmp_path / "run", hang_at=1)
    engine = begin(reaper, run_dir)
    wait_until(lambda: read_state(run_dir))
    adopted = launcher.adopt(run_dir)
    shifted_clock(monkeypatch)

    assert launcher.alive(adopted)
    assert launcher.kill(adopted)
    assert not launcher.alive(adopted)
    assert not lingers(engine.pid)


def write_state(run_dir, pid):
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / STATE_FILE).write_text(json.dumps({"pid": pid, "phase": None, "step": 0, "updated_at": ""}), encoding=ENCODING)
    return run_dir


def test_adopt_finds_nothing_without_a_state_file(tmp_path):
    assert launcher.adopt(tmp_path) is None


def test_adopt_finds_nothing_for_a_dead_pid(tmp_path):
    gone = subprocess.Popen([sys.executable, "-c", ""])
    gone.wait(WAIT_SECONDS)

    assert launcher.adopt(write_state(tmp_path / "run", gone.pid)) is None


def test_adopt_finds_nothing_for_a_live_process_that_is_not_this_run_engine(tmp_path):
    assert launcher.adopt(write_state(tmp_path / "run", os.getpid())) is None


def test_adopt_finds_nothing_for_an_unreadable_state_file(tmp_path):
    (tmp_path / STATE_FILE).write_text("{", encoding=ENCODING)

    assert launcher.adopt(tmp_path) is None


def test_an_engine_whose_pid_now_belongs_to_another_process_is_not_alive_and_is_not_killed(tmp_path, reaper):
    helper = reaper.track(subprocess.Popen(CHILD_COMMAND, stdin=subprocess.DEVNULL))
    stale = launcher.Engine(helper.pid, (tmp_path / "run").absolute(), None)

    assert not launcher.alive(stale)
    assert launcher.kill(stale)
    assert lingers(helper.pid)


def test_a_relative_run_folder_is_the_one_the_engine_writes_in_whatever_its_working_folder(tmp_path, reaper, monkeypatch):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    configure(tmp_path / "run")
    monkeypatch.chdir(tmp_path)
    engine = launcher.start(Path("run"), module=FAKE_MODULE, python_path=FAKE_PATH, cwd=elsewhere)
    reaper.track(engine.process, tmp_path / "run")
    finished(engine)

    assert events_of(tmp_path / "run")[-1]["type"] == FINISHED
    assert not (elsewhere / "run").exists()


@pytest.mark.skipif(not POSIX, reason="an ended process that nobody waited for stays listed only on POSIX")
def test_an_adopted_engine_that_ended_without_being_waited_for_is_not_alive(tmp_path, reaper):
    helper = reaper.track(subprocess.Popen(naming(tmp_path), stdin=subprocess.DEVNULL))
    wait_until(lambda: psutil.Process(helper.pid).status() == psutil.STATUS_ZOMBIE)

    assert not launcher.alive(launcher.Engine(helper.pid, tmp_path.absolute(), None))


def test_an_adopted_engine_has_no_exit_code(tmp_path, reaper):
    helper = reaper.track(subprocess.Popen(naming(tmp_path), stdin=subprocess.DEVNULL))
    adopted = launcher.Engine(helper.pid, tmp_path.absolute(), None)
    helper.wait(WAIT_SECONDS)

    assert launcher.exit_code(adopted) is None


@pytest.mark.parametrize("windows", [False, True], ids=["process group", "no process group"])
def test_kill_reports_failure_when_a_process_of_the_tree_survives_and_kills_it_on_the_next_call(tmp_path, reaper, monkeypatch, windows):
    run_dir = configure(tmp_path / "run", children=1, ignore_commands=True, **LONG_RUN)
    engine = begin(reaper, run_dir)
    survivor = recorded_children(run_dir)[0]
    monkeypatch.setattr(launcher, "WINDOWS", windows)
    really_kill = psutil.Process.kill

    def spare_the_child(process):
        if process.pid != survivor:
            really_kill(process)

    with monkeypatch.context() as sparing:
        sparing.setattr(psutil.Process, "kill", spare_the_child)
        assert not launcher.kill(engine, timeout=SHORT_GRACE)
    assert lingers(survivor)
    assert launcher.kill(engine)
    assert tree_left(engine, run_dir) == []


def stub_interpreter(folder):
    stub = folder / "python-stub"
    stub.write_text(f'#!/bin/sh\n"{sys.executable}" "$@"\nstatus=$?\nexit $status\n', encoding=ENCODING)
    stub.chmod(0o755)
    return stub


@pytest.mark.skipif(not POSIX, reason="the stub is a shell script")
def test_an_engine_started_through_an_interpreter_stub_is_followed_adopted_and_killed_whole(tmp_path, reaper, monkeypatch):
    monkeypatch.setattr(sys, "executable", str(stub_interpreter(tmp_path)))
    run_dir = configure(tmp_path / "run", children=1, **LONG_RUN)
    engine = begin(reaper, run_dir)
    interpreter = interpreter_of(engine)
    children = recorded_children(run_dir)

    assert interpreter not in (None, engine.pid)
    assert events_of(run_dir)[0]["pid"] == interpreter
    wait_until(lambda: read_state(run_dir))
    assert launcher.adopt(run_dir).pid == interpreter
    assert launcher.alive(engine)
    assert launcher.kill(engine)
    assert [pid for pid in [engine.pid, interpreter, *children] if lingers(pid)] == []


def test_the_plugin_root_is_this_plugin_and_the_core_root_holds_the_plugin_api():
    assert launcher.plugin_root().resolve() == PLUGIN_ROOT.resolve()
    assert (launcher.core_root() / "src" / "plugin_api").is_dir()


def test_a_started_engine_that_ended_never_kills_the_process_that_took_its_pid(tmp_path, reaper):
    ended = subprocess.Popen([sys.executable, "-c", "pass"], stdin=subprocess.DEVNULL)
    ended.wait(WAIT_SECONDS)
    stranger = reaper.track(subprocess.Popen([*CHILD_COMMAND, launcher.RUN_DIR_OPTION, str(tmp_path)], stdin=subprocess.DEVNULL))
    engine = launcher.Engine(stranger.pid, tmp_path.absolute(), ended)

    assert not launcher.alive(engine)
    assert launcher.kill(engine)
    with pytest.raises(subprocess.TimeoutExpired):
        stranger.wait(SHORT_GRACE)


def test_an_adopted_engine_whose_command_line_cannot_be_read_is_not_alive_and_is_not_killed(tmp_path, reaper, monkeypatch):
    helper = reaper.track(subprocess.Popen([*CHILD_COMMAND, launcher.RUN_DIR_OPTION, str(tmp_path)], stdin=subprocess.DEVNULL))
    adopted = launcher.Engine(helper.pid, tmp_path.absolute(), None)

    def refused(process):
        raise psutil.AccessDenied(process.pid)

    monkeypatch.setattr(psutil.Process, "cmdline", refused)

    assert not launcher.alive(adopted)
    assert launcher.kill(adopted)
    with pytest.raises(subprocess.TimeoutExpired):
        helper.wait(SHORT_GRACE)
