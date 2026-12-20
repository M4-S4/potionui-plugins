import os
import subprocess
import sys
import time
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Optional

import psutil

if __name__.count(".") >= 2:
    from ..engine.protocol import STOP, Control, read_state
else:
    from engine.protocol import STOP, Control, read_state

ENGINE_MODULE = "engine"
OUTPUT_FILE = "engine.out"
RUN_DIR_OPTION = "--run-dir"
PYTHONPATH = "PYTHONPATH"
ALLOCATOR_VARIABLES = ("PYTORCH_CUDA_ALLOC_CONF", "PYTORCH_HIP_ALLOC_CONF", "PYTORCH_ALLOC_CONF")
EXPANDABLE_SEGMENTS = "expandable_segments:True"
KILL_TIMEOUT = 10.0
POLL_SECONDS = 0.02
WINDOWS = sys.platform == "win32"
SPARED = {}


@dataclass(frozen=True)
class Engine:
    pid: int
    run_dir: Path
    process: Optional[subprocess.Popen]


def plugin_root() -> Path:
    return Path(__file__).resolve().parent.parent


def core_root() -> Path:
    import src.plugin_api

    return Path(src.plugin_api.__file__).resolve().parent.parent.parent


def isolation():
    if WINDOWS:
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def start(run_dir, *, module=ENGINE_MODULE, python_path=None, cwd=None, options=(), output_dir=None) -> Engine:
    run_dir = Path(run_dir).absolute()
    run_dir.mkdir(parents=True, exist_ok=True)
    output_dir = Path(output_dir).absolute() if output_dir is not None else run_dir
    entries = [str(entry) for entry in (python_path if python_path is not None else (plugin_root(), core_root()))]
    inherited = os.environ.get(PYTHONPATH)
    if inherited:
        entries.append(inherited)
    environment = {**os.environ, PYTHONPATH: os.pathsep.join(entries)}
    if not WINDOWS and not any(name in environment for name in ALLOCATOR_VARIABLES):
        environment[ALLOCATOR_VARIABLES[0]] = EXPANDABLE_SEGMENTS
    command = [sys.executable, "-m", module, RUN_DIR_OPTION, str(run_dir), *options]
    with open(output_dir / OUTPUT_FILE, "ab") as output:
        process = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
            cwd=str(cwd if cwd is not None else core_root()), env=environment, **isolation(),
        )
    return Engine(process.pid, run_dir, process)


def names_run_dir(process, run_dir):
    arguments = process.cmdline()
    for option, value in pairwise(arguments):
        if option != RUN_DIR_OPTION:
            continue
        candidate = Path(value)
        if not candidate.is_absolute():
            candidate = Path(process.cwd()) / candidate
        try:
            if os.path.samefile(candidate, run_dir):
                return True
        except OSError:
            continue
    return False


def adopt(run_dir) -> Optional[Engine]:
    try:
        state = read_state(run_dir)
    except (OSError, ValueError):
        return None
    pid = state.get("pid") if isinstance(state, dict) else None
    if not isinstance(pid, int) or isinstance(pid, bool):
        return None
    try:
        process = psutil.Process(pid)
        if not names_run_dir(process, run_dir):
            return None
        return Engine(pid, Path(run_dir), None)
    except psutil.Error:
        return None


def lookup(engine):
    if engine.process is not None and engine.process.poll() is not None:
        return None, False
    try:
        process = psutil.Process(engine.pid)
        if engine.process is None and not names_run_dir(process, engine.run_dir):
            return None, True
        return process, False
    except psutil.NoSuchProcess:
        return None, False
    except psutil.Error:
        return None, True


def lives(process):
    try:
        return process.status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


def alive(engine) -> bool:
    if engine.process is not None and engine.process.poll() is not None:
        return False
    process, _ = lookup(engine)
    return process is not None and lives(process)


def exit_code(engine) -> Optional[int]:
    if engine.process is None:
        return None
    return engine.process.poll()


def wait(engine, timeout) -> bool:
    if engine.process is not None:
        try:
            engine.process.wait(timeout)
        except subprocess.TimeoutExpired:
            return False
        return True
    deadline = time.monotonic() + timeout
    while alive(engine):
        if time.monotonic() >= deadline:
            return False
        time.sleep(POLL_SECONDS)
    return True


def group_members(group):
    members = []
    for pid in psutil.pids():
        try:
            if pid != os.getpid() and os.getpgid(pid) == group:
                members.append(psutil.Process(pid))
        except (OSError, psutil.NoSuchProcess):
            continue
    return members


def tree(engine):
    process, reused = lookup(engine)
    if reused:
        return None, []
    try:
        descendants = process.children(recursive=True) if process is not None else []
    except psutil.NoSuchProcess:
        process, descendants = None, []
    members = {member.pid: member for member in descendants}
    if not WINDOWS:
        members.update((member.pid, member) for member in group_members(engine.pid) if member.pid not in members)
    members.pop(engine.pid, None)
    return process, list(members.values())


def spared(engine, known):
    return [member for member in SPARED.pop(engine.run_dir, []) if member.pid not in known and member.is_running()]


def kill(engine, timeout=KILL_TIMEOUT) -> bool:
    process, descendants = tree(engine)
    descendants += spared(engine, {member.pid for member in descendants})
    targets = ([process] if process is not None else []) + descendants
    for target in targets:
        try:
            target.kill()
        except psutil.NoSuchProcess:
            continue
    deadline = time.monotonic() + timeout
    if engine.process is not None:
        try:
            engine.process.wait(timeout)
        except subprocess.TimeoutExpired:
            pass
        others = descendants
    else:
        others = targets
    remaining = [target for target in others if lives(target)]
    while remaining and time.monotonic() < deadline:
        _, remaining = psutil.wait_procs(remaining, timeout=POLL_SECONDS)
        remaining = [target for target in remaining if lives(target)]
    if remaining:
        SPARED[engine.run_dir] = remaining
    return not remaining and not alive(engine)


def stop(engine, run_dir, grace) -> bool:
    ended = True
    if alive(engine):
        Control(run_dir).request(STOP)
        ended = wait(engine, grace)
    kill(engine)
    return ended
