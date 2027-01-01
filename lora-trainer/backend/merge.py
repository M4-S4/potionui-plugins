import threading

from . import LOGGER, checkpoints, paths, runs
from .engine_modules import checkpoint
from .errors import Conflict, Invalid, NotFound

MERGE_COUNT = 3
MERGING = threading.Lock()
NOT_FINISHED = ("run_not_selecting", "Only a run that finished training and is not being exported can be merged.")
NEEDS_TWO = ("merge_needs_two", "Choose two checkpoints or more to merge.")
MERGE_OF_A_MERGE = ("merge_of_a_merge", "A merged checkpoint cannot be merged again. Choose step checkpoints.")
FAILED = ("merge_failed", "These checkpoints could not be merged.")


def ensure(run_id):
    with MERGING:
        listed = runs.checkpoints_of(run_id)
        if runs.find(run_id)["state"] not in runs.EXPORTABLE:
            return
        chosen = [row for row in listed if not checkpoints.is_merged(row)][-MERGE_COUNT:]
        name = checkpoint.merged_name([row["step"] for row in chosen])
        if len(chosen) < 2 or any(checkpoints.name(row) == name for row in listed) or not all(checkpoints.has_file(run_id, row) for row in chosen):
            return
        try:
            runs.add_merged(run_id, chosen[-1]["step"], _merge(run_id, chosen))
        except Exception:
            LOGGER.exception("The last checkpoints of run %s could not be merged", run_id)


def _merge(run_id, chosen):
    folder = paths.run_folder(run_id)
    return checkpoint.merge_checkpoints(folder, [folder / row["path"] for row in chosen]).relative_to(folder).as_posix()


def _chosen(run_id, checkpoint_ids):
    listed = {row["id"]: row for row in runs.checkpoints_of(run_id)}
    if any(checkpoint_id not in listed for checkpoint_id in checkpoint_ids):
        raise NotFound(*checkpoints.NOT_OF_RUN)
    chosen = sorted((listed[checkpoint_id] for checkpoint_id in set(checkpoint_ids)), key=lambda row: row["step"])
    if len(chosen) < 2:
        raise Invalid(*NEEDS_TWO)
    if any(map(checkpoints.is_merged, chosen)):
        raise Invalid(*MERGE_OF_A_MERGE)
    for row in chosen:
        checkpoints.check_file(run_id, row)
    return listed, chosen


def create(user, run_id, checkpoint_ids):
    runs.get(user, run_id)
    with MERGING:
        if runs.find(run_id)["state"] not in runs.EXPORTABLE:
            raise Conflict(*NOT_FINISHED)
        listed, chosen = _chosen(run_id, checkpoint_ids)
        steps = [row["step"] for row in chosen]
        merged = (row for row in listed.values() if checkpoints.is_merged(row))
        existing = next((row for row in merged if checkpoints.merged_steps(run_id, row) == steps), None)
        if existing is not None and checkpoints.has_file(run_id, existing):
            return existing
        try:
            path = _merge(run_id, chosen)
            return existing or runs.add_merged(run_id, chosen[-1]["step"], path)
        except Exception:
            LOGGER.exception("The chosen checkpoints of run %s could not be merged", run_id)
            raise Conflict(*FAILED) from None
