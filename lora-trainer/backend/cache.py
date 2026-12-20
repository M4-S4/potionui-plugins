import shutil

from . import access, disk, paths, queue, runs
from .errors import Conflict, Forbidden

BYTES = "bytes"
ADMINS_ONLY = ("admins_only", "Only an administrator can see or clear the training cache.")
RUN_ACTIVE = ("run_active", "A run is using the cache. Clear it when no run is preparing, training or paused.")


def _admin(user):
    if not access.is_admin(user):
        raise Forbidden(*ADMINS_ONLY)


def _bytes():
    folder = paths.roots().cache
    return disk.used_bytes(folder) if folder.is_dir() else 0


def size(user):
    _admin(user)
    return {BYTES: _bytes()}


def clear(user):
    _admin(user)
    with runs.LOCK:
        if queue.active() is not None:
            raise Conflict(*RUN_ACTIVE)
        freed = _bytes()
        if paths.roots().cache.exists():
            shutil.rmtree(paths.roots().cache)
    return {BYTES: freed}
