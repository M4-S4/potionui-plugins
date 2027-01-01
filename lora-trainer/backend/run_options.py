import random
from copy import deepcopy
from functools import partial

from . import extra_loras
from .engine_modules import config as engine_config
from .errors import Invalid

RANK = "rank"
ALPHA = "alpha"
MAX_STEPS = "max_steps"
LEARNING_RATE = "learning_rate"
UPSCALE = "upscale"
RESOLUTION = "resolution"
EXTRA_RESOLUTIONS = "extra_resolutions"
SCHEDULER = "scheduler"
WARMUP_STEPS = "warmup_steps"
SEED = "seed"
CHECKPOINT_EVERY = "checkpoint_every"
SAMPLE_EVERY = "sample_every"
SAMPLE_QUALITY = "sample_quality"
SAMPLES_AT_START = "samples_at_start"
SAMPLE_SIDE = "sample_side"
SAMPLE_PROMPTS = "sample_prompts"
IMAGES_PER_PROMPT = "images_per_prompt"
ANCHOR_WEIGHT = "anchor_weight"
RANK_FLOOR = "rank_floor"
FACE_WEIGHT = "face_weight"
WEIGHT_ON_FACE = "weight_on_face"
PRESERVATION = "preservation"
PRESERVATION_EVERY = "preservation_every"
CAPTION_DROPOUT = "caption_dropout"
EMA_DECAY = "ema_decay"
LORA_KIND = "lora_kind"
PROMPT = "prompt"
RANK_LIMIT = 128
ALPHA_LIMIT = 128
LEARNING_RATE_BOUNDS = (1e-6, 1e-2)
MAX_STEPS_LIMIT = 20000
SEED_LIMIT = 2**31 - 1
PROMPTS_LIMIT = 4
PROMPT_LIMIT = 500
IMAGES_PER_PROMPT_LIMIT = 4
PRESERVATION_EVERY_LIMIT = 100
WEIGHT_LIMIT = 1000
EMA_DECAY_LIMIT = 0.9999


def _invalid(name, expected):
    return Invalid("invalid_option", f"{name}: {expected}", items=[name])


def _whole(name, value, low, high):
    if not engine_config.is_whole(value) or not low <= value <= high:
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


def _subset(name, value, options):
    if not isinstance(value, list) or len(set(value)) != len(value) or not all(
        engine_config.is_whole(item) and item in options for item in value
    ):
        raise _invalid(name, f"a list without repeats taken from {', '.join(str(option) for option in options)}")
    return sorted(value, reverse=True)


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


def _alpha(name, value):
    return _real(name, value, lambda alpha: 0 < alpha <= ALPHA_LIMIT, f"a number above 0 and at most {ALPHA_LIMIT}")


def _weight(name, value):
    return _real(name, value, lambda weight: 0 <= weight <= WEIGHT_LIMIT, f"a number from 0 to {WEIGHT_LIMIT}")


def _fraction(name, value):
    return _real(name, value, lambda weight: 0 <= weight <= 1, "a number from 0 to 1")


def _dropout(name, value):
    return _real(name, value, lambda share: 0 <= share < 1, "a number from 0 to less than 1")


def _decay(name, value):
    return _real(name, value, lambda decay: 0 <= decay <= EMA_DECAY_LIMIT, f"a number from 0 to {EMA_DECAY_LIMIT}")


def _learning_rate(name, value):
    low, high = LEARNING_RATE_BOUNDS
    return _real(name, value, lambda rate: low <= rate <= high, f"a number from {low} to {high}")


def choices(adapter) -> dict:
    sides = [*adapter.resolutions, *adapter.larger_resolutions]
    return {
        RESOLUTION: sides, SCHEDULER: list(engine_config.SCHEDULERS), SAMPLE_QUALITY: list(extra_loras.profiles(adapter)),
        SAMPLE_SIDE: list(sides), LORA_KIND: list(adapter.lora_kinds),
    }


def settle(recipe, adapter, dataset, raw) -> dict:
    raw = {} if raw is None else raw
    if not isinstance(raw, dict):
        raise _invalid("options", "a mapping of option names to values")
    max_steps = _whole(MAX_STEPS, raw.get(MAX_STEPS, recipe.max_steps), 1, MAX_STEPS_LIMIT)
    rank = _whole(RANK, raw.get(RANK, recipe.rank), 1, RANK_LIMIT)
    offered = choices(adapter)
    usual = max(adapter.resolutions)
    resolution = _choice(RESOLUTION, raw.get(RESOLUTION, usual), offered[RESOLUTION])
    extras = [side for side in recipe.extra_sides if side in adapter.resolutions and side < resolution <= usual]
    rules = {
        RANK: (rank, _kept),
        ALPHA: (recipe.alpha * rank / recipe.rank, _alpha),
        LEARNING_RATE: (recipe.learning_rate, _learning_rate),
        MAX_STEPS: (max_steps, _kept),
        RESOLUTION: (resolution, _kept),
        SCHEDULER: (recipe.scheduler, partial(_choice, options=offered[SCHEDULER])),
        WARMUP_STEPS: (recipe.warmup_steps, partial(_whole, low=0, high=max_steps)),
        SEED: (random.randint(0, SEED_LIMIT), partial(_whole, low=0, high=SEED_LIMIT)),
        CHECKPOINT_EVERY: (min(recipe.checkpoint_every, max_steps), partial(_whole, low=1, high=max_steps)),
        SAMPLE_EVERY: (min(recipe.sample_every, max_steps), partial(_whole, low=0, high=max_steps)),
        UPSCALE: (False, _flag),
        SAMPLE_QUALITY: (offered[SAMPLE_QUALITY][0], partial(_choice, options=offered[SAMPLE_QUALITY])),
        SAMPLES_AT_START: (True, _flag),
        SAMPLE_SIDE: (usual, partial(_choice, options=offered[SAMPLE_SIDE])),
        SAMPLE_PROMPTS: (recipe.prompts(f"{dataset['trigger_word']} {dataset['class_word']}"), _prompts),
        IMAGES_PER_PROMPT: (1, partial(_whole, low=1, high=IMAGES_PER_PROMPT_LIMIT)),
        ANCHOR_WEIGHT: (0.0, _weight),
        RANK_FLOOR: (0, partial(_whole, low=0, high=rank)),
        FACE_WEIGHT: (1.0, _fraction),
        WEIGHT_ON_FACE: (1.0, _fraction),
        PRESERVATION: (recipe.preservation, _weight),
        EMA_DECAY: (0.0, _decay),
        PRESERVATION_EVERY: (1, partial(_whole, low=1, high=PRESERVATION_EVERY_LIMIT)),
        EXTRA_RESOLUTIONS: (extras, partial(_subset, options=[side for side in offered[RESOLUTION] if side != resolution])),
        CAPTION_DROPOUT: (recipe.caption_dropout, _dropout),
        LORA_KIND: (offered[LORA_KIND][0], partial(_choice, options=offered[LORA_KIND])),
    }
    unknown = sorted(set(raw) - set(rules))
    if unknown:
        raise _invalid(unknown[0], "not a known option")
    return {name: check(name, raw.get(name, default)) for name, (default, check) in rules.items()}


def largest_side(options) -> int:
    return max([options[RESOLUTION], *options[EXTRA_RESOLUTIONS]])


def sample_prompt(value) -> str:
    if not _one_line(value):
        raise _invalid(PROMPT, f"a single line of 1 to {PROMPT_LIMIT} characters")
    return value


def added_steps(value, done) -> int:
    return _whole("steps", value, 1, MAX_STEPS_LIMIT - done)


def with_periods(config, raw) -> dict:
    max_steps = config["training"][MAX_STEPS]
    changed = deepcopy(config)
    for name, section, low in ((CHECKPOINT_EVERY, "checkpoints", 1), (SAMPLE_EVERY, "samples", 0)):
        changed[section]["every_steps"] = _whole(name, raw.get(name, config[section]["every_steps"]), low, max_steps)
    return changed


def periods_of(config) -> dict:
    return {CHECKPOINT_EVERY: config["checkpoints"]["every_steps"], SAMPLE_EVERY: config["samples"]["every_steps"]}


def with_learning_rate(config, value) -> dict:
    changed = deepcopy(config)
    changed["optimizer"]["lr"] = _learning_rate(LEARNING_RATE, value)
    return changed


def with_max_steps(config, max_steps) -> dict:
    changed = deepcopy(config)
    changed["training"][MAX_STEPS] = max_steps
    return changed
