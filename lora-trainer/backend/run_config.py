import os
import random
import tempfile
from copy import deepcopy
from dataclasses import replace
from functools import partial
from pathlib import Path

import yaml

from . import dataset_versions, paths, weights
from .errors import Invalid

if __name__.count(".") >= 2:
    from ..engine import CONFIG_SCHEMA
    from ..engine.config import DEFAULT_TARGETS, LORA_KINDS, SCHEDULERS, load_config
    from ..engine.families import sample_settings
else:
    from engine import CONFIG_SCHEMA
    from engine.config import DEFAULT_TARGETS, LORA_KINDS, SCHEDULERS, load_config
    from engine.families import sample_settings

CONFIG_FILE = "config.yaml"
INIT_FILE = "init.safetensors"
MAX_STEPS = "max_steps"
RANK_LIMIT = 128
ALPHA_LIMIT = 128
LEARNING_RATE_BOUNDS = (1e-6, 1e-2)
MAX_STEPS_LIMIT = 20000
SEED_LIMIT = 2**31 - 1
PROMPTS_LIMIT = 4
PROMPT_LIMIT = 500
UPSCALE = "upscale"
FORMAT = "format"
RESOLUTION = "resolution"
SCHEDULER = "scheduler"
CHECKPOINT_EVERY = "checkpoint_every"
SAMPLE_EVERY = "sample_every"
SAMPLE_QUALITY = "sample_quality"
SAMPLES_AT_START = "samples_at_start"
SAMPLE_SIDE = "sample_side"
SPEED_LORA = "speed_lora"
SPEED_LORA_GONE = ("speed_lora_not_available", "The speed LoRA file of this sample quality is no longer on the server.")
TRAINING_LORA = "training_lora"
LEARNING_RATE = "learning_rate"
ANCHOR_WEIGHT = "anchor_weight"
RANK_FLOOR = "rank_floor"
FACE_WEIGHT = "face_weight"
PRESERVATION = "preservation"
PRESERVATION_EVERY = "preservation_every"
PRESERVATION_EVERY_LIMIT = 100
EXTRA_RESOLUTIONS = "extra_resolutions"
CAPTION_DROPOUT = "caption_dropout"
LORA_KIND = "lora_kind"
WARMUP_STEPS = "warmup_steps"
INIT = "init"
LORA_COMPUTE = "lora_compute"
WEIGHT_LIMIT = 1000
PROMPT = "prompt"
NO_PRESET = (
    "no_memory_preset",
    "No measured memory preset exists for this base model format yet. Use the int8 base model.",
)


def _invalid(name, expected):
    return Invalid("invalid_option", f"{name}: {expected}", items=[name])


def _is_whole(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _whole(name, value, low, high):
    if not _is_whole(value) or not low <= value <= high:
        raise _invalid(name, f"a whole number from {low} to {high}")
    return value


def _real(name, value, accepts, expected):
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not accepts(value):
        raise _invalid(name, expected)
    return float(value)


def _choice(name, value, options):
    if not any(value == option and type(value) is type(option) for option in options):
        raise _invalid(name, f"one of {', '.join(str(option) for option in options)}")
    return value


def _one_line(text):
    return isinstance(text, str) and text.strip() and len(text) <= PROMPT_LIMIT and text.splitlines() == [text]


def _prompts(name, value):
    if not isinstance(value, list) or not 1 <= len(value) <= PROMPTS_LIMIT or not all(map(_one_line, value)):
        raise _invalid(name, f"a list of 1 to {PROMPTS_LIMIT} prompts, each a single line of 1 to {PROMPT_LIMIT} characters")
    return list(value)


def _kept(name, value):
    return value


def _flag(name, value):
    if not isinstance(value, bool):
        raise _invalid(name, "true or false")
    return value


def _weight(name, value):
    return _real(name, value, accepts=lambda weight: 0 <= weight <= WEIGHT_LIMIT, expected=f"a number from 0 to {WEIGHT_LIMIT}")


def _fraction(name, value):
    return _real(name, value, accepts=lambda weight: 0 <= weight <= 1, expected="a number from 0 to 1")


def _subset(name, value, options):
    if not isinstance(value, list) or len(set(value)) != len(value) or not all(_is_whole(item) and item in options for item in value):
        raise _invalid(name, f"a list without repeats taken from {', '.join(str(option) for option in options)}")
    return sorted(value, reverse=True)


def _speed_lora(profile):
    speed = profile.get(SPEED_LORA)
    return None if speed is None else weights.speed_lora(speed["sha256"])


def profiles(adapter) -> dict:
    return {name: profile for name, profile in adapter.sample_profiles.items() if SPEED_LORA not in profile or _speed_lora(profile)}


def missing_training_lora(adapter):
    wanted = adapter.training_lora
    if wanted is None or weights.speed_lora(wanted["sha256"]):
        return None
    return f"{adapter.label} trains only with the training LoRA {wanted['file']}. Add this file to the LoRAs of the server, then come back."


def _training_lora(adapter):
    wanted = adapter.training_lora
    if wanted is None:
        return {}
    refusal = missing_training_lora(adapter)
    if refusal is not None:
        raise Invalid("training_lora_not_available", refusal)
    return {TRAINING_LORA: {**weights.speed_lora(wanted["sha256"]), "strength": wanted["strength"]}}


def choices(adapter) -> dict:
    return {
        RESOLUTION: list(adapter.resolutions), SCHEDULER: list(SCHEDULERS), SAMPLE_QUALITY: list(profiles(adapter)),
        SAMPLE_SIDE: list(adapter.resolutions), LORA_KIND: list(adapter.lora_kinds),
    }


def settle(recipe, adapter, dataset, raw) -> dict:
    raw = {} if raw is None else raw
    if not isinstance(raw, dict):
        raise _invalid("options", "a mapping of option names to values")
    recipe = replace(recipe, **adapter.recipe_settings.get(recipe.id, {}))
    max_steps = _whole(MAX_STEPS, raw.get(MAX_STEPS, recipe.max_steps), 1, MAX_STEPS_LIMIT)
    rank = _whole("rank", raw.get("rank", recipe.rank), 1, RANK_LIMIT)
    offered = choices(adapter)
    resolution = _choice(RESOLUTION, raw.get(RESOLUTION, max(offered[RESOLUTION])), offered[RESOLUTION])
    extras = [side for side in recipe.extra_sides if side in offered[RESOLUTION] and side < resolution]
    rules = {
        "rank": (rank, _kept),
        "alpha": (recipe.alpha, partial(
            _real, accepts=lambda value: 0 < value <= ALPHA_LIMIT, expected=f"a number above 0 and at most {ALPHA_LIMIT}",
        )),
        LEARNING_RATE: (recipe.learning_rate, _learning_rate),
        MAX_STEPS: (max_steps, _kept),
        RESOLUTION: (resolution, _kept),
        SCHEDULER: (recipe.scheduler, partial(_choice, options=offered[SCHEDULER])),
        WARMUP_STEPS: (recipe.warmup_steps, partial(_whole, low=0, high=max_steps)),
        "seed": (random.randint(0, SEED_LIMIT), partial(_whole, low=0, high=SEED_LIMIT)),
        CHECKPOINT_EVERY: (min(recipe.checkpoint_every, max_steps), partial(_whole, low=1, high=max_steps)),
        SAMPLE_EVERY: (min(recipe.sample_every, max_steps), partial(_whole, low=0, high=max_steps)),
        UPSCALE: (False, _flag),
        SAMPLE_QUALITY: (offered[SAMPLE_QUALITY][0], partial(_choice, options=offered[SAMPLE_QUALITY])),
        SAMPLES_AT_START: (True, _flag),
        SAMPLE_SIDE: (max(offered[SAMPLE_SIDE]), partial(_choice, options=offered[SAMPLE_SIDE])),
        "sample_prompts": (recipe.prompts(f"{dataset['trigger_word']} {dataset['class_word']}"), _prompts),
        ANCHOR_WEIGHT: (0.0, _weight),
        RANK_FLOOR: (0, partial(_whole, low=0, high=rank)),
        FACE_WEIGHT: (1.0, _fraction),
        PRESERVATION: (0.0, _weight),
        PRESERVATION_EVERY: (1, partial(_whole, low=1, high=PRESERVATION_EVERY_LIMIT)),
        EXTRA_RESOLUTIONS: (extras, partial(_subset, options=[side for side in offered[RESOLUTION] if side != resolution])),
        CAPTION_DROPOUT: (recipe.caption_dropout, partial(
            _real, accepts=lambda share: 0 <= share < 1, expected="a number from 0 to less than 1",
        )),
        LORA_KIND: (offered[LORA_KIND][0], partial(_choice, options=offered[LORA_KIND])),
    }
    unknown = sorted(set(raw) - set(rules))
    if unknown:
        raise _invalid(unknown[0], "not a known option")
    return {name: check(name, raw.get(name, default)) for name, (default, check) in rules.items()}


def _learning_rate(name, value):
    low, high = LEARNING_RATE_BOUNDS
    return _real(name, value, accepts=lambda rate: low <= rate <= high, expected=f"a number from {low} to {high}")


def sample_prompt(value) -> str:
    if not _one_line(value):
        raise _invalid(PROMPT, f"a single line of 1 to {PROMPT_LIMIT} characters")
    return value


def with_periods(config, raw) -> dict:
    max_steps = config["training"][MAX_STEPS]
    changed = deepcopy(config)
    for name, section, low in ((CHECKPOINT_EVERY, "checkpoints", 1), (SAMPLE_EVERY, "samples", 0)):
        changed[section]["every_steps"] = _whole(name, raw.get(name, config[section]["every_steps"]), low, max_steps)
    return changed


def with_learning_rate(config, value) -> dict:
    changed = deepcopy(config)
    changed["optimizer"]["lr"] = _learning_rate(LEARNING_RATE, value)
    return changed


def added_steps(value, done) -> int:
    return _whole("steps", value, 1, MAX_STEPS_LIMIT - done)


def with_max_steps(config, max_steps) -> dict:
    changed = deepcopy(config)
    changed["training"][MAX_STEPS] = max_steps
    return changed


def periods_of(config) -> dict:
    return {CHECKPOINT_EVERY: config["checkpoints"]["every_steps"], SAMPLE_EVERY: config["samples"]["every_steps"]}


def buckets(adapter, options) -> dict:
    extra = [side**2 for side in options.get(EXTRA_RESOLUTIONS, [])]
    return {"area": options[RESOLUTION] ** 2, "step": adapter.bucket_step, UPSCALE: options[UPSCALE], **({"extra_areas": extra} if extra else {})}


def _preset(adapter, denoiser_format):
    for preset in adapter.memory_presets:
        if preset[FORMAT] == denoiser_format:
            return deepcopy(preset)
    raise Invalid(*NO_PRESET)


def compose(adapter, recipe, dataset, options, found, max_hours, init=None, preset=None) -> dict:
    denoiser_format = found[weights.DENOISER][FORMAT]
    chosen = {role: {"model_id": found[role]["model_id"], "sha256": found[role]["sha256"]} for role in weights.ROLES}
    chosen[weights.DENOISER][FORMAT] = denoiser_format
    preset = preset or _preset(adapter, denoiser_format)
    compute = preset.get(LORA_COMPUTE)
    prompts = list(options["sample_prompts"])
    profile = adapter.sample_profiles[options[SAMPLE_QUALITY]]
    speed = {}
    if SPEED_LORA in profile:
        found_speed = _speed_lora(profile)
        if found_speed is None:
            raise Invalid(*SPEED_LORA_GONE, items=[SAMPLE_QUALITY])
        speed = {SPEED_LORA: {**found_speed, "strength": profile[SPEED_LORA]["strength"]}}
    return {
        "schema": CONFIG_SCHEMA,
        "seed": options["seed"],
        "family": adapter.family,
        "weights": chosen,
        "dataset": {
            "trigger": dataset["trigger_word"],
            "class_word": dataset["class_word"],
            CAPTION_DROPOUT: options[CAPTION_DROPOUT],
            "flip": recipe.flip,
        },
        "buckets": buckets(adapter, options),
        "lora": {
            "rank": options["rank"], "alpha": options["alpha"], "targets": DEFAULT_TARGETS,
            **({ANCHOR_WEIGHT: options[ANCHOR_WEIGHT]} if options[ANCHOR_WEIGHT] else {}),
            **({"rank_by_sigma": options[RANK_FLOOR]} if options[RANK_FLOOR] else {}),
            **({"kind": options[LORA_KIND]} if options[LORA_KIND] != LORA_KINDS[0] else {"compute": compute} if compute else {}),
            **({INIT: init} if init else {}),
        },
        "noise": deepcopy(adapter.noise),
        "optimizer": {
            "name": recipe.optimizer,
            "lr": options[LEARNING_RATE],
            "weight_decay": recipe.weight_decay,
            SCHEDULER: options[SCHEDULER],
            WARMUP_STEPS: options[WARMUP_STEPS],
        },
        "training": {
            "batch_size": recipe.batch_size,
            "grad_accumulation": recipe.grad_accumulation,
            "max_steps": options[MAX_STEPS],
            "max_hours": max_hours,
            "precision": adapter.precision,
            **({"loss_mask": options[FACE_WEIGHT]} if options[FACE_WEIGHT] != 1 else {}),
            **({PRESERVATION: options[PRESERVATION]} if options[PRESERVATION] else {}),
            **({PRESERVATION_EVERY: options[PRESERVATION_EVERY]} if options[PRESERVATION] and options[PRESERVATION_EVERY] != 1 else {}),
            **_training_lora(adapter),
        },
        "memory_preset": {key: value for key, value in preset.items() if key not in (FORMAT, LORA_COMPUTE)},
        "checkpoints": {"every_steps": options[CHECKPOINT_EVERY], "keep_optimizer": recipe.keep_optimizer},
        "samples": {
            "every_steps": options[SAMPLE_EVERY],
            **sample_settings(profile),
            "profile": options[SAMPLE_QUALITY],
            "at_start": options[SAMPLES_AT_START],
            "side": options[SAMPLE_SIDE],
            "prompts": prompts,
            "seeds": list(range(1, len(prompts) + 1)),
            **speed,
        },
    }


def document(run, weight_paths, version_dir, speed_path=None, init_path=None, training_path=None) -> dict:
    full = deepcopy(run["config"])
    if init_path is not None:
        full["lora"][INIT]["path"] = str(Path(init_path).absolute())
    if speed_path is not None:
        full["samples"][SPEED_LORA]["path"] = str(Path(speed_path).absolute())
    if training_path is not None:
        full["training"][TRAINING_LORA]["path"] = str(Path(training_path).absolute())
    full["run_id"] = run["id"]
    for role, path in weight_paths.items():
        full["weights"][role]["path"] = str(Path(path).absolute())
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
    return load_config(path)


def version_of(version_id):
    version = dataset_versions.find(version_id)
    if version is None:
        raise Invalid("dataset_version_not_available", "The dataset version of this run no longer exists.")
    return version


def version_folder(version_id):
    return paths.version_dir(paths.roots(), version_of(version_id)["dataset_id"], version_id)


def located(run) -> dict:
    chosen = run["config"]["weights"]
    weight_paths = {role: weights.locate(chosen[role]["model_id"], chosen[role]["sha256"]) for role in weights.ROLES}
    speed_path, training_path = (
        None if chosen is None else weights.locate(chosen["model_id"], chosen["sha256"])
        for chosen in (run["config"]["samples"].get(SPEED_LORA), run["config"]["training"].get(TRAINING_LORA))
    )
    init_path = paths.run_dir(paths.roots(), run["id"]) / INIT_FILE if INIT in run["config"]["lora"] else None
    return document(run, weight_paths, version_folder(run["dataset_version_id"]), speed_path, init_path, training_path)


def write(run, run_dir) -> None:
    full = located(run)
    full["cache_dir"] = str(paths.roots().cache.absolute())
    parse(full, run_dir)
