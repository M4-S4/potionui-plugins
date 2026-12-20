import asyncio
import logging
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Optional

from . import gpu_guard, launcher, paths, queue, run_config, runs
from .errors import Conflict

if __name__.count(".") >= 2:
    from ..engine.protocol import (
        CACHING_LATENTS, CACHING_TEXT, CHECKPOINT, DONE, ERROR, FAILED, FINISHED, PHASE, PROGRESS, STARTED, STOP, STOPPED,
        TRAINING, YIELD, YIELDED, Control, EngineError, EventReader, read_state,
    )
else:
    from engine.protocol import (
        CACHING_LATENTS, CACHING_TEXT, CHECKPOINT, DONE, ERROR, FAILED, FINISHED, PHASE, PROGRESS, STARTED, STOP, STOPPED,
        TRAINING, YIELD, YIELDED, Control, EngineError, EventReader, read_state,
    )

LOGGER = logging.getLogger("plugins.lora-trainer")
HEARTBEAT_LIMIT = timedelta(seconds=30)
STOP_GRACE = 30.0
STOP_LIMIT = timedelta(seconds=60)
FINISH_WAIT = 5.0
WATCH_INTERVAL = 1.0
ENGINE_FAILED = "The training engine failed. The engine log of this run has the detail."
ENGINE_START = ("engine_start", "The training engine could not start. The engine output of this run has the detail.")
ENGINE_PROTOCOL = "engine_protocol"
INTERNAL = "internal"
SHOWN_CLASSES = ("out_of_memory", "data", "weights", "numeric")
INVALID_TRANSITION = "invalid_transition"
UPDATED_AT = "updated_at"
PHASE_STATES = {CACHING_TEXT: runs.CACHING, CACHING_LATENTS: runs.CACHING, TRAINING: runs.TRAINING}
STATUS_STATES = {DONE: runs.SELECTING, YIELDED: runs.YIELDED}
STOP_ENDINGS = {
    runs.CANCEL: (runs.CANCELLED, {}),
    runs.STOP: (runs.INTERRUPTED, {"interrupted_by": runs.USER}),
    None: (runs.INTERRUPTED, {"interrupted_by": runs.SERVER}),
}


@dataclass
class Tracked:
    engine: launcher.Engine
    started: bool
    asked_at: Optional[datetime] = None


ENGINES = {}
SUBSCRIBERS = []
TICK_LOCK = threading.RLock()
HALTED = threading.Event()
WATCHER = None


def folder(run_id):
    return paths.run_dir(paths.roots(), run_id).absolute()


def subscribe(callback):
    SUBSCRIBERS.append(callback)


def unsubscribe(callback):
    if callback in SUBSCRIBERS:
        SUBSCRIBERS.remove(callback)


def publish(run, event=None):
    for callback in list(SUBSCRIBERS):
        try:
            callback(run, event)
        except Exception:
            LOGGER.exception("A subscriber of the run monitor failed")


def command(run_id, name, payload=None):
    Control(folder(run_id)).request(name, payload)


def request_stop(run_id):
    command(run_id, STOP)


def _clear_control(run_dir):
    directory = Control(run_dir).directory
    if directory.is_dir():
        for entry in directory.iterdir():
            if entry.is_file():
                entry.unlink()


def launch(run):
    refusal = gpu_guard.admit(run)
    if refusal is not None:
        _settle(run["id"], runs.INTERRUPTED, interrupted_by=runs.GPU, error=refusal)
        return
    run_dir = folder(run["id"])
    run_dir.mkdir(parents=True, exist_ok=True)
    _clear_control(run_dir)
    run_config.write(runs.find(run["id"]), run_dir)
    engine = launcher.start(run_dir)
    ENGINES[run["id"]] = Tracked(engine, False)
    current = runs.find(run["id"])
    if current["intent"] in runs.INTENTS:
        request_stop(run["id"])
    publish(current)


def _error(event):
    error_class = event["class"]
    return error_class, event["message"] if error_class in SHOWN_CLASSES else ENGINE_FAILED


def _ending(status, run, error):
    if status == FAILED:
        stored = (run["error_code"], run["error_message"]) if run["error_code"] is not None else None
        return runs.FAILED, {"error": error or stored or (INTERNAL, ENGINE_FAILED)}
    if status == STOPPED:
        return STOP_ENDINGS[run["intent"]]
    return STATUS_STATES[status], {}


def _forget(run_id, waited=0.0):
    tracked = ENGINES.pop(run_id, None)
    if tracked is not None:
        launcher.wait(tracked.engine, waited)
        if not launcher.kill(tracked.engine):
            LOGGER.warning("The engine of run %s could not be killed", run_id)


def _broken(run_id, run_dir):
    size = EventReader(run_dir).path.stat().st_size
    run = runs.absorb(run_id, events_offset=size, moves=((runs.FAILED, {"error": (ENGINE_PROTOCOL, ENGINE_FAILED)}),))
    _forget(run_id)
    publish(run)
    return True


def _batch(events, run, tracked):
    moves, step, error, checkpoints, ended = [], None, None, [], False
    for event in events:
        kind = event["type"]
        if kind == STARTED and tracked is not None:
            tracked.started = True
        elif kind == PHASE and event["phase"] in PHASE_STATES:
            moves.append((PHASE_STATES[event["phase"]], {}))
        elif kind == PROGRESS:
            step = event["step"]
        elif kind == CHECKPOINT:
            checkpoints.append((event["step"], event["path"]))
        elif kind == ERROR:
            error = _error(event)
        elif kind == FINISHED:
            moves.append(_ending(event["status"], run, error))
            step, ended = event["step"], True
    return {"moves": moves, "step": step, "error": error, "checkpoints": checkpoints}, ended


def _read(run_id):
    run_dir = folder(run_id)
    reader = EventReader(run_dir, runs.find(run_id)["events_offset"])
    try:
        events = reader.read()
    except EngineError:
        LOGGER.exception("The events of run %s cannot be read", run_id)
        return _broken(run_id, run_dir)
    if not events:
        return False
    try:
        with runs.LOCK:
            changes, ended = _batch(events, runs.find(run_id), ENGINES.get(run_id))
            run = runs.absorb(run_id, events_offset=reader.offset, **changes)
    except Conflict as refused:
        if refused.code != INVALID_TRANSITION:
            raise
        LOGGER.warning("The events of run %s break the run states: %s", run_id, refused.message)
        return _broken(run_id, run_dir)
    except (KeyError, TypeError):
        LOGGER.exception("The events of run %s are malformed", run_id)
        return _broken(run_id, run_dir)
    for event in events:
        publish(run, event)
    if ended:
        _forget(run_id, FINISH_WAIT)
    return ended


def _beat(run, run_dir):
    try:
        return datetime.fromisoformat(read_state(run_dir)[UPDATED_AT])
    except (OSError, ValueError, TypeError, KeyError):
        return datetime.strptime(run[UPDATED_AT], runs.TIMESTAMP_FORMAT).replace(tzinfo=UTC)


def _settle(run_id, target, **details):
    with runs.LOCK:
        intent = runs.find(run_id)["intent"]
        if intent in runs.INTENTS:
            target, details = STOP_ENDINGS[intent]
        run = runs.transition(run_id, target, **details)
    publish(run)


def _overdue(run_id, tracked, now):
    if runs.find(run_id)["intent"] not in runs.INTENTS:
        return False
    tracked.asked_at = tracked.asked_at or now
    return now - tracked.asked_at > STOP_LIMIT


def follow(run, now):
    run_id = run["id"]
    if _read(run_id):
        return
    tracked = ENGINES.get(run_id)
    if tracked is not None and launcher.alive(tracked.engine) and not _overdue(run_id, tracked, now):
        return
    if tracked is None and now - _beat(runs.find(run_id), folder(run_id)) <= HEARTBEAT_LIMIT:
        return
    if _read(run_id):
        return
    if tracked is None:
        _settle(run_id, runs.INTERRUPTED, interrupted_by=runs.SERVER)
    elif tracked.started:
        _settle(run_id, runs.INTERRUPTED, interrupted_by=runs.ENGINE)
    else:
        _settle(run_id, runs.FAILED, error=ENGINE_START)
    _forget(run_id)


def _requeue():
    for run in runs.in_states((runs.INTERRUPTED,)):
        if run["interrupted_by"] in runs.KEEP_PLACE:
            _settle(run["id"], runs.QUEUED)


def _follow_all(now):
    for run in runs.in_states(runs.RUNNING):
        try:
            follow(run, now)
        except Exception:
            LOGGER.exception("Run %s could not be followed", run["id"])


def tick(now=None):
    now = now or datetime.now(UTC)
    with TICK_LOCK:
        if HALTED.is_set():
            return
        _follow_all(now)
        _requeue()
        if gpu_guard.clear(now):
            queue.pump(launch, now)


def release(ask, now=None):
    with TICK_LOCK:
        if ask:
            for run in runs.in_states(runs.RUNNING):
                Control(folder(run["id"])).request(YIELD)
        _follow_all(now or datetime.now(UTC))
        return bool(runs.in_states(runs.RUNNING))


def reconcile(now=None):
    with TICK_LOCK:
        HALTED.clear()
        for run in runs.in_states(runs.RUNNING):
            if run["id"] in ENGINES:
                continue
            engine = launcher.adopt(folder(run["id"]))
            if engine is not None:
                ENGINES[run["id"]] = Tracked(engine, True)
        tick(now)


def _end(interrupter, grace):
    for run_id, tracked in list(ENGINES.items()):
        try:
            launcher.stop(tracked.engine, folder(run_id), grace)
            _read(run_id)
            if runs.find(run_id)["state"] in runs.RUNNING:
                _settle(run_id, runs.INTERRUPTED, interrupted_by=interrupter)
        except Exception:
            LOGGER.exception("The engine of run %s could not be stopped cleanly", run_id)
        finally:
            _forget(run_id)


def evict(interrupter):
    with TICK_LOCK:
        _end(interrupter, 0.0)


def shutdown(grace=STOP_GRACE):
    stop_watching()
    with TICK_LOCK:
        HALTED.set()
        _end(runs.SERVER, grace)


async def watch(interval=WATCH_INTERVAL):
    while True:
        try:
            await asyncio.to_thread(tick)
        except Exception:
            LOGGER.exception("A tick of the run monitor failed")
        await asyncio.sleep(interval)


def start_watching():
    global WATCHER
    from src.plugin_api.hooks import run_on_app_loop

    if WATCHER is not None and not WATCHER.done():
        return
    WATCHER = run_on_app_loop(watch())


def stop_watching():
    global WATCHER
    if WATCHER is not None:
        WATCHER.cancel()
        WATCHER = None
