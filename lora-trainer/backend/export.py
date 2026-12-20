import hashlib
import itertools
import os
import re
import stat
import threading
from types import SimpleNamespace

from . import PLUGIN_VERSION, dataset_items, merge, monitor, run_config, runs
from .errors import Conflict, Invalid, NotFound

LORA_TYPE = "lora"
SUFFIX = ".safetensors"
NAME_LIMIT = 64
SEPARATOR = "-"
UNSAFE = re.compile(r"[^A-Za-z0-9_-]")
EXECUTE_BITS = stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
POSIX = "posix"
FILE = "file"
TAGGED = "base_model_tagged"
MERGED_KEY = "lora_trainer.merged_steps"
NAMING = threading.Lock()
ROOT_ERROR = "ModelRootError"
NOT_WRITABLE = "model_folder_not_writable"
NOT_SELECTING = ("run_not_selecting", "Only a run that finished training and is not being exported can be exported.")
NOT_INDEXED = ("model_not_indexed", "The server could not add the exported file to its models. Nothing was exported.")


def _engine():
    if __name__.count(".") >= 2:
        from ..engine import checkpoint, config, export, families
    else:
        from engine import checkpoint, config, export, families
    return SimpleNamespace(checkpoint=checkpoint, config=config, export=export, families=families)


def clean_name(name):
    cleaned = UNSAFE.sub(SEPARATOR, name.strip()).strip(SEPARATOR)
    if not 1 <= len(cleaned) <= NAME_LIMIT:
        raise Invalid("invalid_name", f"Give the model a name of 1 to {NAME_LIMIT} letters, digits, dashes or underscores.")
    return cleaned


def _checkpoint(run_id, checkpoint_id):
    row = next((row for row in runs.checkpoints_of(run_id) if row["id"] == checkpoint_id), None)
    if row is None:
        raise NotFound("checkpoint_not_found", "This checkpoint does not belong to this run.")
    source = monitor.folder(run_id) / row["path"] / _engine().checkpoint.LORA_FILE
    if not source.is_file():
        raise Conflict("checkpoint_file_missing", "The file of this checkpoint is no longer there.")
    return row, source


def _config(run_id):
    config = _engine().config
    try:
        return config.load_config(monitor.folder(run_id) / run_config.CONFIG_FILE)
    except config.EngineError:
        raise Conflict("run_config_unreadable", "The settings this run was trained with can no longer be read.") from None


def _metadata(run, row):
    adapter = _engine().families.get(run["config"]["family"])
    config_json = dataset_items.canonical_json(run["config"]).encode("utf-8")
    return {
        **adapter.export_metadata(_config(run["id"])),
        "dataset.version_id": run["dataset_version_id"],
        "dataset.fingerprint": run_config.version_of(run["dataset_version_id"])["fingerprint"],
        "lora_trainer.version": PLUGIN_VERSION,
        "lora_trainer.config_sha256": hashlib.sha256(config_json).hexdigest(),
        "lora_trainer.step": str(row["step"]),
        **({MERGED_KEY: ",".join(map(str, merge.steps_of(run["id"], row)))} if merge.is_merged(row) else {}),
    }


def _claim(run_id):
    with runs.LOCK:
        previous = runs.find(run_id)["state"]
        if previous not in runs.EXPORTABLE:
            raise Conflict(*NOT_SELECTING)
        runs.transition(run_id, runs.EXPORTING)
    return previous


def _target(folder, name, family):
    for number in itertools.count(1):
        target = folder / f"{name}-{family}-v{number}{SUFFIX}"
        if not target.exists():
            return target


def _read(source):
    try:
        return _engine().export.read_lora(source)[0]
    except Exception:
        monitor.LOGGER.exception("The checkpoint file %s could not be read", source.parent.name)
        raise Conflict("checkpoint_unreadable", "The file of this checkpoint cannot be read.") from None


def _folder():
    from src.plugin_api import models

    try:
        return models.model_write_dir(LORA_TYPE)
    except Exception as error:
        if any(base.__name__ == ROOT_ERROR for base in type(error).__mro__):
            raise Invalid(NOT_WRITABLE, f"The server has no model folder it can write the file to. {error}.") from None
        raise


def _save(state, target, metadata):
    _engine().export.save_lora(target, state, metadata)
    if os.name == POSIX:
        os.chmod(target, stat.S_IMODE(target.parent.stat().st_mode) & ~EXECUTE_BITS)


def _index(target, owner_user_id, trigger):
    from src.plugin_api import models

    try:
        outcome = models.index_model_file(target, user_id=owner_user_id)
    except Exception:
        monitor.LOGGER.exception("The exported file %s could not be indexed", target.name)
        raise Conflict(*NOT_INDEXED) from None
    model_id = outcome.get("model_id") or (outcome.get("duplicate_of") or {}).get("id")
    if not model_id:
        raise Conflict(*NOT_INDEXED)
    try:
        models.update_model_metadata(model_id, {models.WellKnownModelMetadataField.TRIGGERS: [trigger]})
    except Exception:
        monitor.LOGGER.exception("The trigger word of the exported file %s could not be stored", target.name)
    return model_id


def _publish(run, row, state, name, metadata):
    folder = _folder()
    target = None
    try:
        with NAMING:
            target = _target(folder, name, run["config"]["family"])
            try:
                _save(state, target, metadata)
            except OSError:
                raise Invalid(NOT_WRITABLE, f"The model folder {folder.name} cannot be written to.") from None
        model_id = _index(target, run["owner_user_id"], run["config"]["dataset"]["trigger"])
        return runs.exported(run["id"], row["id"], model_id), target.name
    except BaseException:
        if target is not None:
            target.unlink(missing_ok=True)
        raise


def export(user, run_id, checkpoint_id, name):
    name = clean_name(name)
    run = runs.get(user, run_id)
    previous = _claim(run_id)
    try:
        row, source = _checkpoint(run_id, checkpoint_id)
        done, file_name = _publish(run, row, _read(source), name, _metadata(run, row))
    except BaseException:
        runs.transition(run_id, previous)
        raise
    return {**done, FILE: file_name, TAGGED: False}
