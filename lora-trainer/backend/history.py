from datetime import datetime
from statistics import median

from . import cards, monitor, run_config, runs

if __name__.count(".") >= 2:
    from ..engine.protocol import COUNT, PHASE, PROGRESS, SAMPLING, STARTED, TRAINING, EngineError, EventReader
else:
    from engine.protocol import COUNT, PHASE, PROGRESS, SAMPLING, STARTED, TRAINING, EngineError, EventReader

CARD = "card"
RUNS_READ = 5
ENOUGH_STEPS = 50
AFTER_PREPARING = (SAMPLING, TRAINING)


def _at(event):
    return datetime.fromisoformat(event["ts"]).timestamp()


def _areas(config):
    buckets = config["buckets"]
    return [buckets["area"], *buckets.get("extra_areas", [])]


def _step_seconds(config, session, pixels, slowdown):
    done = [event for event in session if event["type"] == PROGRESS and event.get("it_s")]
    if not done or done[-1]["step"] - (session[0].get("resumed_step") or 0) < ENOUGH_STEPS:
        return None
    training = config["training"]
    if training.get(run_config.PRESERVATION):
        if slowdown is None:
            return None
        pace = 1 + (slowdown - 1) / training.get(run_config.PRESERVATION_EVERY, 1)
    else:
        pace = 1
    areas = _areas(config)
    return 1 / done[-1]["it_s"] / pace / (sum(areas) / len(areas) / pixels)


def _image_seconds(session):
    started, found = None, []
    for event in session:
        if event["type"] != COUNT or event.get("phase") != SAMPLING:
            continue
        if event["done"] == 0:
            started = event
        elif started is not None and event["done"] == event["total"]:
            found.append((_at(event) - _at(started)) / event["done"])
    return median(found) if found else None


def _preparing_seconds(session):
    if session[0].get("resumed_step"):
        return None
    ready = next((event for event in session if event["type"] == PHASE and event.get("phase") in AFTER_PREPARING), None)
    return None if ready is None else _at(ready) - _at(session[0])


def _sessions(events, card):
    session = None
    for event in events:
        if event.get("type") == STARTED:
            if session:
                yield session
            session = [event] if cards.short(event.get(CARD)) in (None, card) else None
        elif session:
            session.append(event)
    if session:
        yield session


def _read(run_id):
    try:
        return EventReader(monitor.folder(run_id)).read()
    except (EngineError, OSError):
        return []


def _mid(values):
    known = [value for value in values if value is not None]
    return median(known) if known else None


def measured(family, preset_id, card, pixels, slowdown) -> dict:
    recent = [
        run for run in reversed(runs.in_states(runs.EXPORTABLE))
        if run["config"].get("family") == family and run["config"]["memory_preset"].get("id") == preset_id
    ][:RUNS_READ]
    steps, preparing, images = [], [], {}
    for run in recent:
        config = run["config"]
        samples = config["samples"]
        for session in _sessions(_read(run["id"]), card):
            steps.append(_step_seconds(config, session, pixels, slowdown))
            preparing.append(_preparing_seconds(session))
            images.setdefault((samples.get("profile"), samples.get("side")), []).append(_image_seconds(session))
    return {
        "seconds_per_step": _mid(steps),
        "preparing_seconds": _mid(preparing),
        "images": {key: seconds for key, found in images.items() if None not in key and (seconds := _mid(found)) is not None},
    }
