import json
import threading
from datetime import UTC, datetime

from src.plugin_api import generate_ulid

from . import access, dataset_items, datasets
from .errors import Conflict, Forbidden, NotFound

QUEUED = "queued"
PREPARING = "preparing"
CACHING = "caching"
TRAINING = "training"
YIELDED = "yielded"
INTERRUPTED = "interrupted"
SELECTING = "selecting"
EXPORTING = "exporting"
DONE = "done"
FAILED = "failed"
CANCELLED = "cancelled"
STATES = (QUEUED, PREPARING, CACHING, TRAINING, YIELDED, INTERRUPTED, SELECTING, EXPORTING, DONE, FAILED, CANCELLED)
RUNNING = (PREPARING, CACHING, TRAINING)
ACTIVE = RUNNING + (YIELDED,)
FINAL = (DONE, FAILED, CANCELLED)
EXPORTABLE = (SELECTING, DONE)
PENDING = (QUEUED, *ACTIVE, INTERRUPTED)
TRANSITIONS = {
    QUEUED: (PREPARING, CANCELLED),
    PREPARING: (CACHING, YIELDED, INTERRUPTED, SELECTING, FAILED, CANCELLED),
    CACHING: (TRAINING, YIELDED, INTERRUPTED, FAILED, CANCELLED),
    TRAINING: (YIELDED, INTERRUPTED, SELECTING, FAILED, CANCELLED),
    YIELDED: (PREPARING, INTERRUPTED, CANCELLED),
    INTERRUPTED: (QUEUED, SELECTING, CANCELLED),
    SELECTING: (EXPORTING, QUEUED, CANCELLED),
    EXPORTING: (DONE, SELECTING, FAILED),
    DONE: (EXPORTING, QUEUED),
    FAILED: (),
    CANCELLED: (),
}
USER = "user"
ENGINE = "engine"
SERVER = "server"
GENERATION = "generation"
GPU = "gpu"
INTERRUPTERS = (USER, ENGINE, SERVER, GENERATION, GPU)
STOP = "stop"
CANCEL = "cancel"
INTENTS = (STOP, CANCEL)
LOCK = threading.RLock()
TABLE = datasets.RUNS_TABLE
SPANS_TABLE = "lora_trainer_run_spans"
CHECKPOINTS = datasets.CHECKPOINTS_TABLE
KEEP_PLACE = (SERVER, GENERATION)
TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S.%f"
CANCELLED_AT_ONCE = (QUEUED, YIELDED, INTERRUPTED, SELECTING)
RECONFIGURABLE = (QUEUED, *RUNNING, YIELDED, INTERRUPTED)
NOT_RUNNING = ("run_not_running", "This run is not running")
NOT_EXTENDABLE = ("run_not_selecting", "Steps can be added only to a run that finished training and is not being exported.")
LOAD_TEST = "load_test_generation_id"


def stamp(moment):
    return moment.astimezone(UTC).strftime(TIMESTAMP_FORMAT)


def moment_of(value):
    return datetime.strptime(value, TIMESTAMP_FORMAT).replace(tzinfo=UTC)


def _now():
    return stamp(datetime.now(UTC))


def _not_found():
    return NotFound("run_not_found", "This run does not exist")


def _load(row):
    return None if row is None else {**row, "config": json.loads(row["config"])}


def _row(cursor, run_id):
    row = datasets.fetch(cursor, TABLE, run_id)
    if row is None:
        raise _not_found()
    return row


def _write(cursor, run_id, changes):
    assignments = ", ".join(f"{column} = ?" for column in changes)
    cursor.execute(f"UPDATE {TABLE} SET {assignments} WHERE id = ?", (*changes.values(), run_id))
    return _load(datasets.fetch(cursor, TABLE, run_id))


def _check_details(target, interrupted_by, error):
    if target not in STATES:
        raise ValueError(f"unknown run state: {target}")
    if (target == INTERRUPTED) != (interrupted_by is not None) or (
        interrupted_by is not None and interrupted_by not in INTERRUPTERS
    ):
        raise ValueError(f"interrupted_by must be one of {INTERRUPTERS} for {INTERRUPTED} only")
    pair = isinstance(error, tuple) and len(error) == 2 and all(isinstance(part, str) for part in error)
    if (target == FAILED and error is None) or (error is not None and (target not in (FAILED, INTERRUPTED) or not pair)):
        raise ValueError(f"error must be a (code, message) pair, needed for {FAILED} and allowed for {INTERRUPTED}")


def _move(cursor, row, target, interrupted_by=None, error=None):
    if target not in TRANSITIONS[row["state"]]:
        raise Conflict("invalid_transition", f"A run that is {row['state']} cannot become {target}")
    if target in (FAILED, CANCELLED) and row["finished_step"] is not None and row["state"] in PENDING:
        target = SELECTING
    now = _now()
    changes = {"state": target, "updated_at": now, "interrupted_by": interrupted_by}
    if target not in RUNNING:
        changes["intent"] = None
    if target == PREPARING and row["started_at"] is None:
        changes["started_at"] = now
    if target in RUNNING and row["state"] not in RUNNING:
        cursor.execute(
            f"INSERT INTO {SPANS_TABLE} (id, run_id, owner_user_id, started_at) VALUES (?, ?, ?, ?)",
            (generate_ulid(), row["id"], row["owner_user_id"], now),
        )
    if row["state"] in RUNNING and target not in RUNNING:
        cursor.execute(f"UPDATE {SPANS_TABLE} SET ended_at = ? WHERE run_id = ? AND ended_at IS NULL", (now, row["id"]))
    if target in FINAL and row["finished_at"] is None:
        changes["finished_at"] = now
    if target == QUEUED and row["interrupted_by"] not in KEEP_PLACE:
        changes["queued_at"] = now
    if target == QUEUED:
        changes["error_code"], changes["error_message"] = None, None
    if error is not None:
        changes["error_code"], changes["error_message"] = error
    return _write(cursor, row["id"], changes)


def insert(owner_user_id, dataset_version_id, base_model_id, base_model_sha256, config, start_after=None, idle_minutes=None, run_id=None):
    from src.plugin_api import db

    run_id = run_id or generate_ulid()
    now = _now()
    with LOCK, db.get_cursor() as cursor:
        cursor.execute(
            f"INSERT INTO {TABLE} (id, owner_user_id, dataset_version_id, base_model_id, base_model_sha256, config, state,"
            " queued_at, created_at, updated_at, start_after, idle_minutes) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, owner_user_id, dataset_version_id, base_model_id, base_model_sha256,
             dataset_items.canonical_json(config), QUEUED, now, now, now,
             None if start_after is None else stamp(start_after), idle_minutes or None),
        )
        return _load(datasets.fetch(cursor, TABLE, run_id))


def find(run_id):
    from src.plugin_api import db

    with db.get_cursor() as cursor:
        return _load(datasets.fetch(cursor, TABLE, run_id))


def get(user, run_id):
    datasets.check_id(run_id, "run")
    run = find(run_id)
    if run is None or not access.can_see(user, run["owner_user_id"]):
        raise _not_found()
    return run


def _select(where, parameters, order):
    from src.plugin_api import db

    with db.get_cursor() as cursor:
        cursor.execute(f"SELECT * FROM {TABLE} {where} ORDER BY id {order}", parameters)
        return [_load(dict(row)) for row in cursor.fetchall()]


def owned_by(user_id):
    return _select("WHERE owner_user_id = ?", (user_id,), "DESC")


def spans_of(user_id):
    from src.plugin_api import db

    with db.get_cursor() as cursor:
        cursor.execute(f"SELECT started_at, ended_at FROM {SPANS_TABLE} WHERE owner_user_id = ?", (user_id,))
        return [(row["started_at"], row["ended_at"]) for row in cursor.fetchall()]


def list_for(user):
    if access.is_admin(user):
        return _select("", (), "DESC")
    return owned_by(user.id)


def in_states(states):
    states = tuple(states)
    return _select(f"WHERE state IN ({', '.join('?' for _ in states)})", states, "ASC")


def transition(run_id, target, *, interrupted_by=None, error=None):
    from src.plugin_api import db

    _check_details(target, interrupted_by, error)
    with LOCK, db.get_cursor() as cursor:
        return _move(cursor, _row(cursor, run_id), target, interrupted_by, error)


def absorb(run_id, *, events_offset, moves=(), step=None, error=None, checkpoints=()):
    from src.plugin_api import db

    for target, details in moves:
        _check_details(target, details.get("interrupted_by"), details.get("error"))
    changes = {"events_offset": events_offset}
    if step is not None:
        changes["step"] = step
    if error is not None:
        changes["error_code"], changes["error_message"] = error
    with LOCK, db.get_cursor() as cursor:
        row = _row(cursor, run_id)
        for target, details in moves:
            if target != row["state"]:
                row = _move(cursor, row, target, details.get("interrupted_by"), details.get("error"))
        for checkpoint_step, path in checkpoints:
            cursor.execute(f"SELECT id FROM {CHECKPOINTS} WHERE run_id = ? AND step = ?", (run_id, checkpoint_step))
            if cursor.fetchone() is None:
                cursor.execute(
                    f"INSERT INTO {CHECKPOINTS} (id, run_id, step, path, created_at) VALUES (?, ?, ?, ?, ?)",
                    (generate_ulid(), run_id, checkpoint_step, path, _now()),
                )
        return _write(cursor, run_id, {**changes, "updated_at": _now()})


def checkpoints_of(run_id):
    from src.plugin_api import db

    with db.get_cursor() as cursor:
        cursor.execute(f"SELECT * FROM {CHECKPOINTS} WHERE run_id = ? ORDER BY step", (run_id,))
        return [dict(row) for row in cursor.fetchall()]


def add_merged(run_id, step, path):
    from src.plugin_api import db

    checkpoint_id = generate_ulid()
    with db.get_cursor() as cursor:
        cursor.execute(
            f"INSERT INTO {CHECKPOINTS} (id, run_id, step, path, samples, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (checkpoint_id, run_id, step, path, dataset_items.canonical_json([]), _now()),
        )
    return next(row for row in checkpoints_of(run_id) if row["id"] == checkpoint_id)


def samples_of(checkpoint):
    return None if checkpoint["samples"] is None else json.loads(checkpoint["samples"])


def unscore(checkpoint_id):
    from src.plugin_api import db

    with db.get_cursor() as cursor:
        cursor.execute(f"UPDATE {CHECKPOINTS} SET samples = NULL, identity_score = NULL WHERE id = ?", (checkpoint_id,))


def score_checkpoint(checkpoint_id, samples, identity_score):
    from src.plugin_api import db

    with db.get_cursor() as cursor:
        cursor.execute(
            f"UPDATE {CHECKPOINTS} SET samples = ?, identity_score = ? WHERE id = ?",
            (dataset_items.canonical_json(samples), identity_score, checkpoint_id),
        )


def exported(run_id, checkpoint_id, model_id):
    from src.plugin_api import db

    with LOCK, db.get_cursor() as cursor:
        _move(cursor, _row(cursor, run_id), DONE)
        return _write(cursor, run_id, {"chosen_checkpoint_id": checkpoint_id, "output_model_id": model_id, LOAD_TEST: None})


def load_tested(run_id, generation_id):
    from src.plugin_api import db

    with LOCK, db.get_cursor() as cursor:
        _row(cursor, run_id)
        return _write(cursor, run_id, {LOAD_TEST: generation_id})


def record(run_id, *, step=None, events_offset=None):
    from src.plugin_api import db

    changes = {key: value for key, value in (("step", step), ("events_offset", events_offset)) if value is not None}
    with LOCK, db.get_cursor() as cursor:
        _row(cursor, run_id)
        _write(cursor, run_id, {**changes, "updated_at": _now()})


def stop(user, run_id):
    from src.plugin_api import db

    get(user, run_id)
    with LOCK, db.get_cursor() as cursor:
        row = _row(cursor, run_id)
        if row["state"] in RUNNING:
            intent = CANCEL if row["intent"] == CANCEL else STOP
            return _write(cursor, run_id, {"intent": intent, "updated_at": _now()}), True
        if row["state"] == YIELDED:
            return _move(cursor, row, INTERRUPTED, interrupted_by=USER), False
        raise Conflict(*NOT_RUNNING)


def cancel(user, run_id):
    from src.plugin_api import db

    get(user, run_id)
    with LOCK, db.get_cursor() as cursor:
        row = _row(cursor, run_id)
        if row["state"] in CANCELLED_AT_ONCE:
            return _move(cursor, row, CANCELLED), False
        if row["state"] in RUNNING:
            return _write(cursor, run_id, {"intent": CANCEL, "updated_at": _now()}), True
        if row["state"] == EXPORTING:
            raise Conflict("run_exporting", "This run is being exported and can no longer be cancelled")
        raise Conflict("run_finished", "This run has already finished")


def resume(user, run_id, edit=None):
    from src.plugin_api import db

    get(user, run_id)
    if not access.can_train(user):
        raise Forbidden(*datasets.TRAINING_NOT_ALLOWED)
    with LOCK, db.get_cursor() as cursor:
        row = _row(cursor, run_id)
        if row["state"] != INTERRUPTED:
            raise Conflict("run_not_resumable", "Only an interrupted run can be resumed")
        if edit is not None:
            _write(cursor, run_id, {"config": dataset_items.canonical_json(edit(_load(row)["config"]))})
        return _move(cursor, row, QUEUED)


def extend(user, run_id, finished_step, edit):
    from src.plugin_api import db

    get(user, run_id)
    with LOCK, db.get_cursor() as cursor:
        row = _row(cursor, run_id)
        if row["state"] not in EXPORTABLE:
            raise Conflict(*NOT_EXTENDABLE)
        row = _write(cursor, run_id, {
            "config": dataset_items.canonical_json(edit(_load(row)["config"])), "finished_step": finished_step,
            "finished_at": None, "start_after": None, "idle_minutes": None,
        })
        return _move(cursor, row, QUEUED)


def finish(user, run_id):
    from src.plugin_api import db

    get(user, run_id)
    with LOCK, db.get_cursor() as cursor:
        row = _row(cursor, run_id)
        if row["state"] != INTERRUPTED:
            raise Conflict("run_not_interrupted", "Only an interrupted run can be finished at its last checkpoint")
        _write(cursor, run_id, {"error_code": None, "error_message": None})
        return _move(cursor, row, SELECTING)


def steer(user, run_id):
    from src.plugin_api import db

    get(user, run_id)
    with LOCK, db.get_cursor() as cursor:
        row = _load(_row(cursor, run_id))
        if row["state"] not in RUNNING or row["intent"] is not None:
            raise Conflict(*NOT_RUNNING)
        return row


def reconfigure(user, run_id, edit):
    from src.plugin_api import db

    get(user, run_id)
    with LOCK, db.get_cursor() as cursor:
        row = _load(_row(cursor, run_id))
        if row["state"] not in RECONFIGURABLE:
            raise Conflict("run_training_over", "This run has finished training")
        config = dataset_items.canonical_json(edit(row["config"]))
        return _write(cursor, run_id, {"config": config, "updated_at": _now()}), row["state"] in RUNNING
