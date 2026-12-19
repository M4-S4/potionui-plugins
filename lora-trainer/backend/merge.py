import threading
from types import SimpleNamespace

from . import monitor, runs

MERGE_COUNT = 3
MERGING = threading.Lock()


def _engine():
    if __name__.count(".") >= 2:
        from ..engine import checkpoint
    else:
        from engine import checkpoint
    return SimpleNamespace(checkpoint=checkpoint)


def exportable(folder, row):
    return (folder / row["path"] / _engine().checkpoint.LORA_FILE).is_file()


def is_merged(row):
    return row["path"].rsplit("/", 1)[-1].startswith(_engine().checkpoint.MERGED_PREFIX)


def ensure(run_id):
    engine = _engine()
    with MERGING:
        listed = runs.checkpoints_of(run_id)
        if runs.find(run_id)["state"] not in runs.EXPORTABLE or any(map(is_merged, listed)):
            return
        chosen = listed[-MERGE_COUNT:]
        folder = monitor.folder(run_id)
        if len(chosen) < 2 or not all(exportable(folder, row) for row in chosen):
            return
        try:
            merged = engine.checkpoint.merge_checkpoints(folder, [folder / row["path"] for row in chosen])
        except Exception:
            monitor.LOGGER.exception("The last checkpoints of run %s could not be merged", run_id)
            return
        runs.add_merged(run_id, chosen[-1]["step"], merged.relative_to(folder).as_posix())


def steps_of(run_id, row):
    return _engine().checkpoint.merged_steps(monitor.folder(run_id) / row["path"])
