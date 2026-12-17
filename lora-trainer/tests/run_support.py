from backend import runs

from .conftest import ULID
from .dataset_support import ADMIN, OWNER, make_user

MODEL = "model-1"
SHA256 = "a" * 64
MEASURED = {"driver_peak_mib": 11483, "idle_mib": 862}
CONFIG = {
    "rank": 16, "steps": 1200, "optimizer": {"name": "adamw", "lr": 0.0001}, "tags": ["b", "a"],
    "memory_preset": {"measured": MEASURED},
}
ERROR = ("engine_crashed", "The training engine stopped")
TRAINED = (runs.PREPARING, runs.CACHING, runs.TRAINING)
SELECTED = (*TRAINED, runs.SELECTING)
EXPORTED = (*SELECTED, runs.EXPORTING)
PATHS = {
    runs.QUEUED: (),
    runs.PREPARING: (runs.PREPARING,),
    runs.CACHING: (runs.PREPARING, runs.CACHING),
    runs.TRAINING: TRAINED,
    runs.YIELDED: (*TRAINED, runs.YIELDED),
    runs.INTERRUPTED: (runs.PREPARING, runs.INTERRUPTED),
    runs.SELECTING: SELECTED,
    runs.EXPORTING: EXPORTED,
    runs.DONE: (*EXPORTED, runs.DONE),
    runs.FAILED: (runs.PREPARING, runs.FAILED),
    runs.CANCELLED: (runs.CANCELLED,),
}


def user(user_id):
    return make_user(user_id, admin=user_id == ADMIN)


def details(target):
    if target == runs.INTERRUPTED:
        return {"interrupted_by": runs.INTERRUPTERS[1]}
    if target == runs.FAILED:
        return {"error": ERROR}
    return {}


def move(run, target):
    return runs.transition(run["id"], target, **details(target))


def walk(run, state):
    for target in PATHS[state]:
        run = move(run, target)
    return run


def create(owner=OWNER, config=CONFIG):
    return runs.insert(owner, ULID, MODEL, SHA256, config)


def at(state, owner=OWNER):
    return walk(create(owner), state)
