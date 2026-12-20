import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from engine import ENGINE_VERSION
from engine.errors import EngineError
from engine.protocol import (
    CACHING_LATENTS, CACHING_TEXT, CHECKPOINT, DONE, ENCODING, ERROR, FAILED, FINISHED, PHASE, PROGRESS, RELEASED, STARTED,
    STOP, STOPPED, TRAINING, WARNING, YIELD, YIELDED, Control, EventWriter, Heartbeat, replace_with_retry,
)

CONFIG_FILE = "fake.json"
CHILDREN_FILE = "children.json"
INTERPRETER_FILE = "interpreter.json"
FAMILY = "fake"
DEVICE = "cpu"
CHECKPOINTS_DIR = "checkpoints"
COMPLETE_FILE = "complete"
STEP_PREFIX = "step-"
STEP_DIGITS = 8
NOTHING_TO_SAVE = "no training step was made since the last checkpoint, so no checkpoint was written"
DEFAULTS = {
    "steps": 3,
    "step_seconds": 0.01,
    "checkpoint_every": 1,
    "children": 0,
    "ignore_commands": False,
    "crash_at": None,
    "fail_at": None,
    "die_before_start": False,
    "hang_at": None,
    "caching_seconds": 0,
}
HEARTBEAT_SECONDS = 0.05
CHILD_COMMAND = (sys.executable, "-c", "import time; time.sleep(600)")
CRASH_CODE = 3
EARLY_CODE = 2
FAILURE_CODE = 1
LEARNING_RATE = 1e-4
EMA_DECAY = 0.9
EARLY_MESSAGE = "fake engine: told to die before start"
FAILURE_MESSAGE = "fake engine: told to fail at step {}"
ENDINGS = {STOP: STOPPED, YIELD: YIELDED}


def step_name(step):
    return f"{STEP_PREFIX}{step:0{STEP_DIGITS}d}"


def latest_complete(run_dir):
    checkpoints = Path(run_dir) / CHECKPOINTS_DIR
    if not checkpoints.is_dir():
        return None
    found = []
    for path in checkpoints.iterdir():
        digits = path.name.removeprefix(STEP_PREFIX)
        named = path.name.startswith(STEP_PREFIX) and len(digits) >= STEP_DIGITS and digits.isdigit()
        if named and (path / COMPLETE_FILE).is_file():
            found.append(int(digits))
    return max(found, default=None)


def load_options(run_dir):
    path = Path(run_dir) / CONFIG_FILE
    if not path.is_file():
        return dict(DEFAULTS)
    return {**DEFAULTS, **json.loads(path.read_text(encoding=ENCODING))}


def write_json(path, value):
    handle, temporary = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    with os.fdopen(handle, "w", encoding=ENCODING) as stream:
        json.dump(value, stream)
    replace_with_retry(temporary, path)


class Ending(Exception):
    def __init__(self, status):
        super().__init__(status)
        self.status = status


class FakeRun:
    def __init__(self, run_dir, options):
        self.run_dir = Path(run_dir)
        self.options = options
        self.events = EventWriter(run_dir)
        self.control = Control(run_dir)
        self.phase = None
        self.step = 0
        self.saved_step = 0
        self.loss_ema = None
        self.children = []
        self.stop_beating = threading.Event()
        self.beating = threading.Thread(target=self.beat, daemon=True)

    def main(self):
        try:
            return self.conclude()
        finally:
            self.stop_beating.set()
            if self.beating.is_alive():
                self.beating.join()
            for child in self.children:
                child.kill()
                child.wait()

    def conclude(self):
        try:
            status = self.execute()
        except Ending as ending:
            status = ending.status
        except EngineError as error:
            self.events.emit(ERROR, **error.as_event())
            self.events.emit(FINISHED, status=FAILED, step=self.step)
            return FAILURE_CODE
        if status == YIELDED:
            self.events.emit(RELEASED)
        self.events.emit(FINISHED, status=status, step=self.step)
        return 0

    def beat(self):
        heartbeat = Heartbeat(self.run_dir)
        while True:
            heartbeat.beat(self.phase, self.step)
            if self.stop_beating.is_set():
                return
            self.stop_beating.wait(HEARTBEAT_SECONDS)

    def execute(self):
        resumed_step = latest_complete(self.run_dir)
        if resumed_step is not None:
            self.step = self.saved_step = resumed_step
        write_json(self.run_dir / INTERPRETER_FILE, {"pid": os.getpid(), "parent": os.getppid()})
        self.events.emit(
            STARTED, run_id=self.run_dir.absolute().name, family=FAMILY, engine_version=ENGINE_VERSION, pid=os.getpid(),
            device=DEVICE, resumed_step=resumed_step,
        )
        self.beating.start()
        self.spawn_children()
        if self.step >= self.options["steps"]:
            return DONE
        for phase in (CACHING_TEXT, CACHING_LATENTS):
            self.enter(phase)
            self.check_commands()
            time.sleep(self.options["caching_seconds"])
        self.enter(TRAINING)
        self.check_commands()
        self.train()
        return DONE

    def spawn_children(self):
        for _ in range(self.options["children"]):
            self.children.append(subprocess.Popen(CHILD_COMMAND, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL))
        if self.children:
            write_json(self.run_dir / CHILDREN_FILE, [child.pid for child in self.children])

    def enter(self, phase):
        self.phase = phase
        self.events.emit(PHASE, phase=phase)

    def check_commands(self):
        if self.options["ignore_commands"]:
            return
        commands = self.control.poll()
        if CHECKPOINT in commands and not self.save():
            self.events.emit(WARNING, message=NOTHING_TO_SAVE)
        for command, status in ENDINGS.items():
            if command in commands:
                self.save()
                raise Ending(status)

    def train(self):
        total = self.options["steps"]
        while self.step < total:
            self.train_step()
            last = self.step >= total
            if self.step % self.options["checkpoint_every"] == 0:
                self.save()
            if not last:
                self.check_commands()
        self.save()

    def train_step(self):
        target = self.step + 1
        if target == self.options["crash_at"]:
            os._exit(CRASH_CODE)
        if target == self.options["fail_at"]:
            raise EngineError("internal", FAILURE_MESSAGE.format(target), {"step": target})
        if target == self.options["hang_at"]:
            threading.Event().wait()
        seconds = self.options["step_seconds"]
        time.sleep(seconds)
        self.step = target
        loss = 1 / target
        self.loss_ema = loss if self.loss_ema is None else EMA_DECAY * self.loss_ema + (1 - EMA_DECAY) * loss
        it_s = 1 / seconds if seconds else None
        eta_s = (self.options["steps"] - target) * seconds
        self.events.emit(
            PROGRESS, step=target, total=self.options["steps"], loss=loss, loss_ema=self.loss_ema, lr=LEARNING_RATE,
            it_s=it_s, vram_peak_mb=None, vram_reserved_mb=None, eta_s=eta_s,
        )

    def save(self):
        if self.saved_step == self.step:
            return False
        path = self.run_dir / CHECKPOINTS_DIR / step_name(self.step)
        path.mkdir(parents=True, exist_ok=True)
        (path / COMPLETE_FILE).touch()
        self.saved_step = self.step
        self.events.emit(CHECKPOINT, step=self.step, path=path.relative_to(self.run_dir).as_posix())
        return True


def main(run_dir):
    options = load_options(run_dir)
    if options["die_before_start"]:
        print(EARLY_MESSAGE, file=sys.stderr, flush=True)
        return EARLY_CODE
    return FakeRun(run_dir, options).main()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", required=True)
    sys.exit(main(parser.parse_args().run_dir))
