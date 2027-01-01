import shutil
from uuid import uuid4

from . import LOGGER, checkpoints, disk, merge, renders, runs
from .engine_modules import checkpoint
from .errors import Conflict, Invalid

NOT_FINISHED = ("run_not_selecting", "Only the checkpoints of a run that finished training and is not being exported can be deleted.")
NONE_CHOSEN = ("no_checkpoint_chosen", "Choose one checkpoint or more to delete.")
DRAWING = ("render_busy", "Samples are being drawn for this run. Wait until they are done to delete a checkpoint.")
FAILED = ("checkpoint_not_deleted", "The files of this checkpoint could not be deleted. They may be in use: try again in a moment.")


def _discard(run_id, row):
    folder = checkpoints.folder(run_id, row)
    size = disk.used_bytes(folder)
    try:
        retired = folder.with_name(f"{checkpoint.TEMPORARY_PREFIX}{uuid4().hex}")
        folder.rename(retired)
        shutil.rmtree(retired)
    except OSError:
        LOGGER.exception("The checkpoint %s of run %s could not be deleted", folder.name, run_id)
        raise Conflict(*FAILED) from None
    return size


def remove(user, run_id, checkpoint_ids):
    runs.get(user, run_id)
    if not checkpoint_ids:
        raise Invalid(*NONE_CHOSEN)
    renders.state(run_id)
    with merge.MERGING, renders.LOCK, runs.LOCK:
        if runs.find(run_id)["state"] not in runs.EXPORTABLE:
            raise Conflict(*NOT_FINISHED)
        if renders.drawing(run_id):
            raise Conflict(*DRAWING)
        rows = [checkpoints.find(run_id, checkpoint_id) for checkpoint_id in dict.fromkeys(checkpoint_ids)]
        for row in rows:
            checkpoints.check_file(run_id, row)
        return sum(_discard(run_id, row) for row in rows)
