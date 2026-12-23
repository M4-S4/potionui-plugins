import threading
from types import SimpleNamespace

from . import monitor, runs
from .errors import Conflict, Invalid, NotFound

MERGE_COUNT = 3
MERGING = threading.Lock()
NOT_FINISHED = ("run_not_selecting", "Only a run that finished training and is not being exported can be merged.")
NEEDS_TWO = ("merge_needs_two", "Choose two checkpoints or more to merge.")
MERGE_OF_A_MERGE = ("merge_of_a_merge", "A merged checkpoint cannot be merged again. Choose step checkpoints.")
NOT_OF_RUN = ("checkpoint_not_found", "This checkpoint does not belong to this run.")
FILE_MISSING = ("checkpoint_file_missing", "The file of this checkpoint is no longer there.")
FAILED = ("merge_failed", "These checkpoints could not be merged.")


def _engine():
    if __name__.count(".") >= 2:
        from ..engine import checkpoint
    else:
        from engine import checkpoint
    return SimpleNamespace(checkpoint=checkpoint)


def lora_file(folder, row):
    return folder / row["path"] / _engine().checkpoint.LORA_FILE


def exportable(folder, row):
    return lora_file(folder, row).is_file()


def _name(row):
    return row["path"].rsplit("/", 1)[-1]


def is_merged(row):
    return _name(row).startswith(_engine().checkpoint.MERGED_PREFIX)


def ensure(run_id):
    with MERGING:
        listed = runs.checkpoints_of(run_id)
        if runs.find(run_id)["state"] not in runs.EXPORTABLE:
            return
        chosen = [row for row in listed if not is_merged(row)][-MERGE_COUNT:]
        folder = monitor.folder(run_id)
        name = _engine().checkpoint.merged_name([row["step"] for row in chosen])
        if any(_name(row) == name for row in listed) or len(chosen) < 2 or not all(exportable(folder, row) for row in chosen):
            return
        try:
            _merge(run_id, folder, chosen)
        except Exception:
            monitor.LOGGER.exception("The last checkpoints of run %s could not be merged", run_id)


def _merge(run_id, folder, chosen):
    merged = _engine().checkpoint.merge_checkpoints(folder, [folder / row["path"] for row in chosen])
    return runs.add_merged(run_id, chosen[-1]["step"], merged.relative_to(folder).as_posix())


def steps_of(run_id, row):
    return _engine().checkpoint.merged_steps(monitor.folder(run_id) / row["path"])


def _chosen(run_id, folder, checkpoint_ids):
    listed = {row["id"]: row for row in runs.checkpoints_of(run_id)}
    if any(checkpoint_id not in listed for checkpoint_id in checkpoint_ids):
        raise NotFound(*NOT_OF_RUN)
    chosen = sorted((listed[checkpoint_id] for checkpoint_id in set(checkpoint_ids)), key=lambda row: row["step"])
    if len(chosen) < 2:
        raise Invalid(*NEEDS_TWO)
    if any(map(is_merged, chosen)):
        raise Invalid(*MERGE_OF_A_MERGE)
    if not all(exportable(folder, row) for row in chosen):
        raise Conflict(*FILE_MISSING)
    return listed, chosen


def create(user, run_id, checkpoint_ids):
    runs.get(user, run_id)
    folder = monitor.folder(run_id)
    with MERGING:
        if runs.find(run_id)["state"] not in runs.EXPORTABLE:
            raise Conflict(*NOT_FINISHED)
        listed, chosen = _chosen(run_id, folder, checkpoint_ids)
        steps = [row["step"] for row in chosen]
        existing = next((row for row in listed.values() if is_merged(row) and steps_of(run_id, row) == steps), None)
        if existing is not None:
            return existing
        try:
            return _merge(run_id, folder, chosen)
        except Exception:
            monitor.LOGGER.exception("The chosen checkpoints of run %s could not be merged", run_id)
            raise Conflict(*FAILED) from None
