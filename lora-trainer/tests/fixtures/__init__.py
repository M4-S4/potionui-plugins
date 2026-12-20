import json
import os
import subprocess
import sys
import time
from pathlib import Path

import psutil

from engine.protocol import ENCODING, EventReader

from .fake_engine import CHILDREN_FILE, CONFIG_FILE, INTERPRETER_FILE

FIXTURES_DIR = Path(__file__).resolve().parent
PLUGIN_ROOT = FIXTURES_DIR.parents[1]
FAKE_MODULE = "fake_engine"
FAKE_PATH = (FIXTURES_DIR, PLUGIN_ROOT)
WAIT_SECONDS = 15
POLL_SECONDS = 0.01
POSIX = sys.platform != "win32"


def configure(run_dir, **options):
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / CONFIG_FILE).write_text(json.dumps(options), encoding=ENCODING)
    return run_dir


def fake_command(run_dir):
    return [sys.executable, "-m", FAKE_MODULE, "--run-dir", str(run_dir)]


def fake_env():
    return {**os.environ, "PYTHONPATH": os.pathsep.join(map(str, FAKE_PATH))}


def wait_until(predicate, timeout=WAIT_SECONDS):
    deadline = time.monotonic() + timeout
    while True:
        value = predicate()
        if value:
            return value
        if time.monotonic() > deadline:
            raise AssertionError(f"condition not met within {timeout} s")
        time.sleep(POLL_SECONDS)


def events_of(run_dir):
    return EventReader(run_dir).read()


def of_type(events, event_type):
    return [event for event in events if event["type"] == event_type]


def wait_for_event(run_dir, event_type, **fields):
    def found():
        return [
            event for event in of_type(events_of(run_dir), event_type)
            if all(event.get(key) == value for key, value in fields.items())
        ]

    return wait_until(found)[-1]


def recorded_children(run_dir):
    path = Path(run_dir) / CHILDREN_FILE
    return wait_until(lambda: path.is_file() and json.loads(path.read_text(encoding=ENCODING)))


def interpreter_of(engine):
    path = Path(engine.run_dir) / INTERPRETER_FILE
    record = wait_until(lambda: path.is_file() and json.loads(path.read_text(encoding=ENCODING)))
    return record["pid"] if engine.pid in (record["pid"], record["parent"]) else None


def lingers(pid):
    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


class Reaper:
    def __init__(self):
        self.processes = []
        self.run_dirs = []

    def track(self, process=None, run_dir=None):
        if process is not None:
            self.processes.append(process)
        if run_dir is not None:
            self.run_dirs.append(Path(run_dir))
        return process

    def pids(self):
        pids = {getattr(process, "pid", process) for process in self.processes}
        for run_dir in self.run_dirs:
            path = run_dir / CHILDREN_FILE
            if path.is_file():
                pids.update(json.loads(path.read_text(encoding=ENCODING)))
        return pids

    def reap(self):
        targets = []
        for pid in self.pids() - {os.getpid()}:
            try:
                root = psutil.Process(pid)
                targets.extend([*root.children(recursive=True), root])
            except psutil.NoSuchProcess:
                continue
        for target in targets:
            try:
                target.kill()
            except psutil.NoSuchProcess:
                continue
        for process in self.processes:
            if isinstance(process, subprocess.Popen):
                process.wait(WAIT_SECONDS)


def reaping():
    instance = Reaper()
    yield instance
    instance.reap()
