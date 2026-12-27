import shutil

from . import disk, paths, run_config, runs
from .engine_modules import checkpoint, run_files
from .errors import Conflict

BYTES = "bytes"
NOT_FINAL = ("run_not_final", "Only a run that is done, failed or cancelled can be cleaned up.")


def _targets(run):
    folder = paths.run_folder(run["id"])
    kept = {folder / row["path"] for row in runs.checkpoints_of(run["id"]) if row["id"] == run["chosen_checkpoint_id"]}
    checkpoints = folder / checkpoint.CHECKPOINTS_DIR
    found = [folder / run_files.TEXT_CACHE, folder / run_files.LATENT_CACHE, folder / run_config.INIT_FILE]
    for path in checkpoints.iterdir() if checkpoints.is_dir() else ():
        found.extend([path / name for name in checkpoint.RESUME_FILES] if path in kept else [path])
    return [path for path in found if path.exists()]


def _size(path):
    return disk.used_bytes(path) if path.is_dir() else path.stat().st_size


def _plan(user, run_id):
    run = runs.get(user, run_id)
    if run["state"] not in runs.FINAL:
        raise Conflict(*NOT_FINAL)
    return {path: _size(path) for path in _targets(run)}


def estimate(user, run_id):
    return {BYTES: sum(_plan(user, run_id).values())}


def purge(user, run_id):
    freed = 0
    for path, size in _plan(user, run_id).items():
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
        freed += size
    return {BYTES: freed}
