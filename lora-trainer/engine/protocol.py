import json
import math
import os
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from .errors import EngineError

STARTED = "started"
PHASE = "phase"
COUNT = "count"
PROGRESS = "progress"
SAMPLE = "sample"
CHECKPOINT = "checkpoint"
RELEASED = "released"
WARNING = "warning"
ERROR = "error"
FINISHED = "finished"
MEMORY = "memory"
EVENT_TYPES = (STARTED, PHASE, COUNT, PROGRESS, SAMPLE, CHECKPOINT, RELEASED, WARNING, ERROR, FINISHED, MEMORY)
CACHING_TEXT = "caching_text"
CACHING_LATENTS = "caching_latents"
TRAINING = "training"
SAMPLING = "sampling"
EXPORTING = "exporting"
PHASES = (CACHING_TEXT, CACHING_LATENTS, TRAINING, SAMPLING, EXPORTING)
STOP = "stop"
YIELD = "yield"
PERIODS = "periods"
COMMANDS = (STOP, YIELD, CHECKPOINT, SAMPLE, PERIODS)
CLAIMED_PREFIX = ".claimed-"
DONE = "done"
STOPPED = "stopped"
YIELDED = "yielded"
FAILED = "failed"
STATUSES = (DONE, STOPPED, YIELDED, FAILED)
RESERVED_FIELDS = ("type", "ts")
EVENTS_FILE = "events.jsonl"
LOSS_FILE = "loss.jsonl"
STATE_FILE = "state.json"
CONTROL_DIR = "control"
ENCODING = "utf-8"
NEWLINE = b"\n"
REPLACE_ATTEMPTS = 21
REPLACE_DELAY = 0.05


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").removesuffix("+00:00") + "Z"


def finite(value):
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {key: finite(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [finite(item) for item in value]
    return value


class EventWriter:
    def __init__(self, run_dir):
        self.path = Path(run_dir) / EVENTS_FILE
        self.lock = threading.Lock()

    def emit(self, event_type, **fields):
        if event_type not in EVENT_TYPES:
            raise ValueError(f"unknown event type {event_type!r}")
        for name in RESERVED_FIELDS:
            if name in fields:
                raise ValueError(f"field {name!r} is reserved")
        event = {"type": event_type, "ts": utc_now(), **finite(fields)}
        line = json.dumps(event, allow_nan=False).encode(ENCODING) + NEWLINE
        with self.lock, open(self.path, "ab") as handle:
            handle.write(line)
            handle.flush()
            os.fsync(handle.fileno())
        return event


def loss_records(run_dir):
    try:
        lines = (Path(run_dir) / LOSS_FILE).read_text(encoding=ENCODING).splitlines()
    except FileNotFoundError:
        return []
    records = []
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


class LossLog:
    def __init__(self, run_dir):
        self.path = Path(run_dir) / LOSS_FILE

    def start(self, kept_step):
        kept = [] if kept_step is None else [record for record in loss_records(self.path.parent) if record.get("step", 0) <= kept_step]
        self.path.write_text("".join(json.dumps(record) + "\n" for record in kept), encoding=ENCODING)

    def write(self, records):
        with open(self.path, "a", encoding=ENCODING) as handle:
            handle.write("".join(json.dumps(finite(record), allow_nan=False) + "\n" for record in records))


class EventReader:
    def __init__(self, run_dir, offset=0):
        self.path = Path(run_dir) / EVENTS_FILE
        self.offset = offset

    def read(self):
        try:
            with open(self.path, "rb") as handle:
                handle.seek(self.offset)
                data = handle.read()
        except FileNotFoundError:
            return []
        end = data.rfind(NEWLINE) + 1
        events = []
        position = self.offset
        for line in data[:end].splitlines(keepends=True):
            try:
                events.append(json.loads(line))
            except ValueError as error:
                raise EngineError(
                    "internal",
                    f"event line at byte offset {position} is not valid JSON",
                    {"offset": position, "reason": str(error)},
                ) from error
            position += len(line)
        self.offset += end
        return events


class Control:
    def __init__(self, run_dir):
        self.directory = Path(run_dir) / CONTROL_DIR

    def request(self, command, payload=None):
        if command not in COMMANDS:
            raise ValueError(f"unknown command {command!r}")
        self.directory.mkdir(parents=True, exist_ok=True)
        target = self.directory / command
        if payload is None:
            target.touch()
        else:
            write_atomically(target, json.dumps(payload))

    def poll(self, commands=COMMANDS):
        pending = {}
        for command in commands:
            claimed = self.directory / f"{CLAIMED_PREFIX}{command}"
            try:
                os.replace(self.directory / command, claimed)
            except FileNotFoundError:
                continue
            pending[command] = read_payload(claimed.read_text(encoding=ENCODING))
            claimed.unlink()
        return pending


def read_payload(text):
    if not text:
        return None
    try:
        payload = json.loads(text)
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def replace_with_retry(source, target):
    for attempt in range(REPLACE_ATTEMPTS):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == REPLACE_ATTEMPTS - 1:
                raise
            time.sleep(REPLACE_DELAY)


class Heartbeat:
    def __init__(self, run_dir):
        self.directory = Path(run_dir)
        self.path = self.directory / STATE_FILE

    def beat(self, phase, step):
        write_atomically(self.path, json.dumps({"pid": os.getpid(), "phase": phase, "step": step, "updated_at": utc_now()}))


def write_atomically(path, text):
    handle, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding=ENCODING) as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        replace_with_retry(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise


def read_state(run_dir):
    try:
        text = (Path(run_dir) / STATE_FILE).read_text(encoding=ENCODING)
    except FileNotFoundError:
        return None
    return json.loads(text)
