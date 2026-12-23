import hashlib
import shutil
from contextlib import contextmanager
from types import SimpleNamespace

from . import dataset_versions, datasets, merge, monitor, paths, run_config, runs
from .errors import Conflict, Invalid, NotFound

START_FROM = "start_from"
FAMILY = "family"
WARMUP_STEPS = 50
WARMUP_SCHEDULER = "constant_with_warmup"
NOT_FOUND = ("source_not_found", "The LoRA to start from is not a checkpoint of one of your runs.")
NOT_FINISHED = ("source_not_finished", "Only a run that finished training can be the start of another one.")
FILE_GONE = ("source_file_missing", "The file of the LoRA to start from was cleaned up.")
OTHER_BASE = ("source_other_base", "The LoRA to start from was trained on another base model. Choose the base model it was trained on.")


def shape(config) -> dict:
    lora = config["lora"]
    return {"rank": lora["rank"], "alpha": lora["alpha"], run_config.LORA_KIND: lora.get("kind", run_config.LORA_KINDS[0])}


def _own(user, run_id, checkpoint_id):
    datasets.check_id(run_id, "run")
    run = runs.find(run_id)
    if run is None or run["owner_user_id"] != user.id:
        raise NotFound(*NOT_FOUND)
    row = next((row for row in runs.checkpoints_of(run_id) if row["id"] == checkpoint_id), None)
    if row is None:
        raise NotFound(*NOT_FOUND)
    return run, row


def find(user, asked, family, base_sha256):
    if asked is None:
        return None
    run, row = _own(user, asked["run_id"], asked["checkpoint_id"])
    if run["state"] not in runs.EXPORTABLE:
        raise Conflict(*NOT_FINISHED)
    path = merge.lora_file(monitor.folder(run["id"]), row)
    if not path.is_file():
        raise Conflict(*FILE_GONE)
    if run["config"][FAMILY] != family or run["base_model_sha256"] != base_sha256:
        raise Invalid(*OTHER_BASE)
    with path.open("rb") as stream:
        sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
    return SimpleNamespace(run=run, step=row["step"], path=path, sha256=sha256)


def _warmup(max_steps=None):
    steps = min(WARMUP_STEPS, max_steps) if type(max_steps) is int and max_steps > 0 else WARMUP_STEPS
    return {run_config.SCHEDULER: WARMUP_SCHEDULER, run_config.WARMUP_STEPS: steps}


def options(origin, raw):
    if origin is None or not isinstance(raw, (dict, type(None))):
        return raw
    asked, fixed = raw or {}, shape(origin.run["config"])
    for name, value in fixed.items():
        if asked.get(name, value) != value:
            raise Invalid("invalid_option", f"{name}: {value}, as in the LoRA this run starts from", items=[name])
    warmup = {} if run_config.SCHEDULER in asked or run_config.WARMUP_STEPS in asked else _warmup(asked.get(run_config.MAX_STEPS))
    return {**warmup, **asked, **fixed}


def init(origin):
    return None if origin is None else {"run_id": origin.run["id"], "step": origin.step, "sha256": origin.sha256}


@contextmanager
def prepared(origin, run_id):
    folder = paths.run_dir(paths.roots(), run_id)
    folder.mkdir(parents=True, exist_ok=True)
    try:
        if origin is not None:
            shutil.copyfile(origin.path, folder / run_config.INIT_FILE)
        yield
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def _dataset_name(names, run):
    version = dataset_versions.find(run["dataset_version_id"])
    return names.get(version["dataset_id"]) if version else None


def _checkpoint(row):
    return {"id": row["id"], "step": row["step"], "merged": merge.is_merged(row)}


def offered(user) -> list:
    names = {dataset["id"]: dataset["name"] for dataset in datasets.list_for(user)}
    found = []
    for run in runs.owned_by(user.id):
        if run["state"] not in runs.EXPORTABLE:
            continue
        kept = [_checkpoint(row) for row in runs.checkpoints_of(run["id"]) if merge.exportable(monitor.folder(run["id"]), row)]
        if kept:
            found.append({
                "run_id": run["id"], "dataset": _dataset_name(names, run), "base_model_id": run["base_model_id"],
                "finished_at": run["finished_at"] or run["updated_at"], "options": {**shape(run["config"]), **_warmup()}, "checkpoints": kept,
            })
    return found
