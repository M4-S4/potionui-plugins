import os
import tempfile
from copy import deepcopy
from pathlib import Path

import yaml

from . import dataset_versions, extra_loras, paths, weights
from . import run_options as names
from .engine_modules import config as engine_config
from .engine_modules import families
from .errors import Invalid

CONFIG_FILE = "config.yaml"
INIT_FILE = "init.safetensors"
FORMAT = "format"
INIT = "init"
LORA_COMPUTE = "lora_compute"
SPEED_LORA_GONE = ("speed_lora_not_available", "The speed LoRA file of this sample quality is no longer on the server.")
NO_PRESET = (
    "no_memory_preset",
    "No measured memory preset exists for this base model format yet. Use the int8 base model.",
)


def buckets(adapter, options) -> dict:
    extra = [side**2 for side in options.get(names.EXTRA_RESOLUTIONS, [])]
    return {
        "area": options[names.RESOLUTION] ** 2, "step": adapter.bucket_step, names.UPSCALE: options[names.UPSCALE],
        **({"extra_areas": extra} if extra else {}),
    }


def _preset(adapter, denoiser_format):
    for preset in adapter.memory_presets:
        if preset[FORMAT] == denoiser_format:
            return deepcopy(preset)
    raise Invalid(*NO_PRESET)


def _weights(found):
    chosen = {role: {"model_id": found[role]["model_id"], "sha256": found[role]["sha256"]} for role in weights.ROLES}
    chosen[weights.DENOISER][FORMAT] = found[weights.DENOISER][FORMAT]
    return chosen


def _lora(options, compute, init):
    section = {"rank": options[names.RANK], "alpha": options[names.ALPHA], "targets": engine_config.DEFAULT_TARGETS}
    if options[names.ANCHOR_WEIGHT]:
        section[names.ANCHOR_WEIGHT] = options[names.ANCHOR_WEIGHT]
    if options[names.RANK_FLOOR]:
        section["rank_by_sigma"] = options[names.RANK_FLOOR]
    if options[names.LORA_KIND] != engine_config.LORA_KINDS[0]:
        section["kind"] = options[names.LORA_KIND]
    elif compute:
        section["compute"] = compute
    if init:
        section[INIT] = init
    return section


def _training(adapter, recipe, options, max_hours):
    section = {
        "batch_size": recipe.batch_size,
        "grad_accumulation": recipe.grad_accumulation,
        names.MAX_STEPS: options[names.MAX_STEPS],
        "max_hours": max_hours,
        "precision": adapter.precision,
    }
    if options[names.FACE_WEIGHT] != 1:
        section["loss_mask"] = options[names.FACE_WEIGHT]
    if options[names.WEIGHT_ON_FACE] != 1:
        section["face_loss"] = options[names.WEIGHT_ON_FACE]
    if options[names.PRESERVATION]:
        section[names.PRESERVATION] = options[names.PRESERVATION]
        if options[names.PRESERVATION_EVERY] != 1:
            section[names.PRESERVATION_EVERY] = options[names.PRESERVATION_EVERY]
    if options[names.EMA_DECAY]:
        section[names.EMA_DECAY] = options[names.EMA_DECAY]
    training_lora = extra_loras.training(adapter)
    if training_lora is not None:
        section[extra_loras.TRAINING_LORA] = training_lora
    return section


def _samples(adapter, options):
    quality, prompts = options[names.SAMPLE_QUALITY], options[names.SAMPLE_PROMPTS] * options[names.IMAGES_PER_PROMPT]
    profile = adapter.sample_profiles[quality]
    speed = extra_loras.speed(profile)
    if speed is None and extra_loras.SPEED_LORA in profile:
        raise Invalid(*SPEED_LORA_GONE, items=[names.SAMPLE_QUALITY])
    return {
        "every_steps": options[names.SAMPLE_EVERY],
        **families.sample_settings(profile),
        "profile": quality,
        "at_start": options[names.SAMPLES_AT_START],
        "side": options[names.SAMPLE_SIDE],
        "prompts": prompts,
        "seeds": list(range(1, len(prompts) + 1)),
        **({extra_loras.SPEED_LORA: speed} if speed else {}),
    }


def compose(adapter, recipe, dataset, options, found, max_hours, init=None, preset=None) -> dict:
    preset = preset or _preset(adapter, found[weights.DENOISER][FORMAT])
    samples = _samples(adapter, options)
    return {
        "schema": engine_config.CONFIG_SCHEMA,
        "seed": options[names.SEED],
        "family": adapter.family,
        "weights": _weights(found),
        "dataset": {
            "trigger": dataset["trigger_word"],
            "class_word": dataset["class_word"],
            names.CAPTION_DROPOUT: options[names.CAPTION_DROPOUT],
            "flip": recipe.flip,
        },
        "buckets": buckets(adapter, options),
        "lora": _lora(options, preset.get(LORA_COMPUTE), init),
        "noise": deepcopy(adapter.noise),
        "optimizer": {
            "name": recipe.optimizer,
            "lr": options[names.LEARNING_RATE],
            "weight_decay": recipe.weight_decay,
            names.SCHEDULER: options[names.SCHEDULER],
            names.WARMUP_STEPS: options[names.WARMUP_STEPS],
        },
        "training": _training(adapter, recipe, options, max_hours),
        "memory_preset": {key: value for key, value in preset.items() if key not in (FORMAT, LORA_COMPUTE)},
        "checkpoints": {"every_steps": options[names.CHECKPOINT_EVERY], "keep_optimizer": recipe.keep_optimizer},
        "samples": samples,
    }


def _point(entry, path):
    entry["path"] = str(Path(path).absolute())


def document(run, weight_paths, version_dir, speed_path=None, init_path=None, training_path=None) -> dict:
    full = deepcopy(run["config"])
    for role, path in weight_paths.items():
        _point(full["weights"][role], path)
    for section, name, path in (
        ("lora", INIT, init_path), ("samples", extra_loras.SPEED_LORA, speed_path), ("training", extra_loras.TRAINING_LORA, training_path),
    ):
        if path is not None:
            _point(full[section][name], path)
    full["run_id"] = run["id"]
    full["dataset"]["version_dir"] = str(Path(version_dir).absolute())
    return full


def _store(content, path):
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            yaml.safe_dump(content, stream, sort_keys=False)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def parse(content, folder):
    path = Path(folder) / CONFIG_FILE
    _store(content, path)
    return engine_config.load_config(path)


def _located(chosen):
    return None if chosen is None else weights.locate(chosen["model_id"], chosen["sha256"])


def located(run) -> dict:
    config = run["config"]
    weight_paths = {role: _located(config["weights"][role]) for role in weights.ROLES}
    speed_path = _located(config["samples"].get(extra_loras.SPEED_LORA))
    training_path = _located(config["training"].get(extra_loras.TRAINING_LORA))
    init_path = paths.run_folder(run["id"]) / INIT_FILE if INIT in config["lora"] else None
    return document(run, weight_paths, dataset_versions.folder(run["dataset_version_id"]), speed_path, init_path, training_path)


def write(run, run_dir) -> None:
    full = located(run)
    full["cache_dir"] = str(paths.roots().cache.absolute())
    parse(full, run_dir)
