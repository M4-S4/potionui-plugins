from . import disk, paths, runs
from .engine_modules import checkpoint
from .errors import Conflict, NotFound

NOT_OF_RUN = ("checkpoint_not_found", "This checkpoint does not belong to this run.")
FILE_MISSING = ("checkpoint_file_missing", "The file of this checkpoint is no longer there.")


def find(run_id, checkpoint_id, missing=NOT_OF_RUN):
    row = next((row for row in runs.checkpoints_of(run_id) if row["id"] == checkpoint_id), None)
    if row is None:
        raise NotFound(*missing)
    return row


def folder(run_id, row):
    return paths.run_folder(run_id) / row["path"]


def lora_file(run_id, row):
    return folder(run_id, row) / checkpoint.LORA_FILE


def has_file(run_id, row):
    return lora_file(run_id, row).is_file()


def size(run_id, row):
    return disk.used_bytes(folder(run_id, row)) if has_file(run_id, row) else 0


def check_file(run_id, row):
    if not has_file(run_id, row):
        raise Conflict(*FILE_MISSING)


def name(row):
    return row["path"].rsplit("/", 1)[-1]


def is_merged(row):
    return name(row).startswith(checkpoint.MERGED_PREFIX)


def merged_steps(run_id, row):
    return checkpoint.merged_steps(folder(run_id, row)) or [int(step) for step in checkpoint.STEP_PATTERN.findall(name(row))]


def samples_name(row):
    return name(row) if is_merged(row) else checkpoint.step_name(row["step"])
