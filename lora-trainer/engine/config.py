import math
import re
from dataclasses import MISSING, dataclass, fields
from pathlib import Path

import yaml

from . import CONFIG_SCHEMA
from .errors import EngineError

SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")
ABSOLUTE_PATH_PATTERN = re.compile(r"/|[A-Za-z]:[\\/]|\\\\[^\\/]")
INT8_CONVROT = "int8_convrot"
BF16 = "bf16"
ADAMW = "adamw"
CONSTANT = "constant"
ALL_BLOCKS = "all"
NOISE_SAMPLER = "truncated_logit_normal"
FIXED_GRID = "fixed_grid"
NOISE_SAMPLERS = (NOISE_SAMPLER, FIXED_GRID)
DEFAULT_TARGETS = "default"
LORA_KINDS = ("lora", "lokr")
CAPTION_STYLES = ("prose", "tags", "json")
AUTO_FACTOR = -1
COMPUTE_FLOAT32, COMPUTE_MODEL = LORA_COMPUTES = ("float32", "model")
OPTIMIZER_NAMES = (ADAMW, "adafactor")
SCHEDULERS = (CONSTANT, "constant_with_warmup", "cosine")
CHECKPOINTING_MODES = (ALL_BLOCKS, "none")
COMPILE_OFF = "off"
COMPILE_BLOCKS = "blocks"
COMPILE_MODES = (COMPILE_OFF, COMPILE_BLOCKS)
BUCKET_STEP_MULTIPLE = 16
VRAM_BOUNDS = 2


@dataclass(frozen=True)
class DenoiserWeights:
    model_id: str
    sha256: str
    format: str
    path: str


@dataclass(frozen=True)
class ComponentWeights:
    model_id: str
    sha256: str
    path: str


@dataclass(frozen=True)
class Weights:
    denoiser: DenoiserWeights
    text_encoder: ComponentWeights
    vae: ComponentWeights


@dataclass(frozen=True)
class Dataset:
    version_dir: str
    trigger: str
    class_word: str
    caption_dropout: float
    flip: bool


@dataclass(frozen=True)
class Buckets:
    area: int
    step: int
    upscale: bool
    extra_areas: tuple = ()


@dataclass(frozen=True)
class Init:
    run_id: str
    step: int
    sha256: str
    path: str | None = None


@dataclass(frozen=True)
class Lora:
    rank: int
    alpha: float
    targets: str
    anchor_weight: float = 0.0
    rank_by_sigma: int | None = None
    kind: str = LORA_KINDS[0]
    factor: int = AUTO_FACTOR
    compute: str = LORA_COMPUTES[0]
    init: Init | None = None


@dataclass(frozen=True)
class Noise:
    sampler: str
    logit_mean: float
    logit_std: float
    cutoff: float
    uniform_ratio: float
    grid_steps: int
    shift: float = 1.0
    sigmas: tuple = ()


@dataclass(frozen=True)
class OptimizerConfig:
    name: str
    lr: float
    weight_decay: float
    scheduler: str
    warmup_steps: int = 0


@dataclass(frozen=True)
class LoraFile:
    model_id: str
    sha256: str
    strength: float
    path: str | None = None


@dataclass(frozen=True)
class Training:
    batch_size: int
    grad_accumulation: int
    max_steps: int
    max_hours: float
    precision: str
    loss_mask: float = 1.0
    face_loss: float = 1.0
    preservation: float = 0.0
    preservation_every: int = 1
    preservation_area: int | None = None
    training_lora: LoraFile | None = None
    ema_decay: float = 0.0


@dataclass(frozen=True)
class MemoryPreset:
    id: str
    vram_gb: tuple
    ram_gb_min: float
    gradient_checkpointing: str
    offloaded_blocks: int
    measured: dict | None = None
    text_encoder_on_cpu: bool = False
    decode_on_cpu: bool = False
    compile: str = COMPILE_OFF
    unchecked_blocks: int = 0
    text_encoder_gpu_min_free_mib: int | None = None


@dataclass(frozen=True)
class Checkpoints:
    every_steps: int
    keep_optimizer: bool


@dataclass(frozen=True)
class Samples:
    every_steps: int
    steps: int
    cfg: float
    shift: float
    prompts: tuple
    seeds: tuple
    profile: str | None = None
    at_start: bool = True
    side: int | None = None
    speed_lora: LoraFile | None = None


@dataclass(frozen=True)
class RunConfig:
    schema: int
    run_id: str
    seed: int
    family: str
    weights: Weights
    dataset: Dataset
    buckets: Buckets
    lora: Lora
    noise: Noise
    optimizer: OptimizerConfig
    training: Training
    memory_preset: MemoryPreset
    checkpoints: Checkpoints
    samples: Samples
    cache_dir: str | None = None


def _fail(key, reason):
    raise EngineError("config", f"{key}: {reason}", {"key": key})


def _join(prefix, name):
    return f"{prefix}.{name}" if prefix else name


def is_real(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def is_whole(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _accepts_all(number):
    return True


def _with(expectation):
    return f" {expectation}" if expectation else ""


def _real(accepts=_accepts_all, expectation=""):
    def read(value, key):
        if not is_real(value) or not accepts(value):
            _fail(key, f"must be a number{_with(expectation)}")
        return float(value)

    return read


def _whole(accepts=_accepts_all, expectation=""):
    def read(value, key):
        if not is_whole(value) or not accepts(value):
            _fail(key, f"must be an integer{_with(expectation)}")
        return value

    return read


def _text(value, key):
    if not isinstance(value, str) or not value:
        _fail(key, "must be a non-empty string")
    return value


def _flag(value, key):
    if not isinstance(value, bool):
        _fail(key, "must be true or false")
    return value


def _choice(options):
    def read(value, key):
        if value not in options or not isinstance(value, str):
            _fail(key, f"must be one of {', '.join(options)}")
        return value

    return read


def _exactly(expected):
    return _choice((expected,))


def _absolute_path(value, key):
    if not isinstance(value, str) or not ABSOLUTE_PATH_PATTERN.match(value):
        _fail(key, "must be an absolute path")
    return value


def _sha256(value, key):
    if not isinstance(value, str) or not SHA256_PATTERN.fullmatch(value):
        _fail(key, "must be 64 lowercase hexadecimal characters")
    return value


def _list_of(read_item):
    def read(value, key):
        if not isinstance(value, list):
            _fail(key, "must be a list")
        return tuple(read_item(item, key) for item in value)

    return read


def _vram(value, key):
    bounds = _list_of(_real())(value, key)
    if len(bounds) != VRAM_BOUNDS or bounds[0] > bounds[1]:
        _fail(key, "must be a list of two numbers, the low one first")
    return bounds


def _measured(value, key):
    if value is not None and not isinstance(value, dict):
        _fail(key, "must be null or a mapping")
    return value


def _section(cls, rules, check=None):
    required = {item.name: item.default is MISSING for item in fields(cls)}

    def read(raw, key):
        if not isinstance(raw, dict):
            _fail(key, "must be a mapping")
        for name in raw:
            if name not in rules:
                _fail(_join(key, name), "unknown key")
        values = {}
        for name, rule in rules.items():
            if name in raw:
                values[name] = rule(raw[name], _join(key, name))
            elif required[name]:
                _fail(_join(key, name), "missing key")
        if check is not None:
            check(values, key)
        return cls(**values)

    return read


def _check_noise(values, key):
    grid = values["sampler"] == FIXED_GRID
    if grid != bool(values.get("sigmas")):
        _fail(_join(key, "sigmas"), f"must be a list of sigmas with the {FIXED_GRID} sampler, and only with it")


def _check_limits(values, key):
    if values["max_steps"] == 0 and values["max_hours"] == 0:
        _fail(_join(key, "max_steps"), "max_steps and max_hours cannot both be 0")


def _check_extra_areas(values, key):
    areas = values.get("extra_areas", ())
    if values["area"] in areas or len(set(areas)) != len(areas):
        _fail(_join(key, "extra_areas"), "must not repeat an area")


def _check_lora(values, key):
    if values.get("rank_by_sigma", 0) > values["rank"]:
        _fail(_join(key, "rank_by_sigma"), "must not be more than the rank")
    if values.get("kind", LORA_KINDS[0]) != LORA_KINDS[0] and values.get("compute", LORA_COMPUTES[0]) != LORA_COMPUTES[0]:
        _fail(_join(key, "compute"), f"must be {LORA_COMPUTES[0]} unless the kind is {LORA_KINDS[0]}")


def _check_sample_pairs(values, key):
    if len(values["prompts"]) != len(values["seeds"]):
        _fail(_join(key, "seeds"), "must have as many entries as prompts")


_POSITIVE = lambda number: number > 0
_NON_NEGATIVE = lambda number: number >= 0
_AT_LEAST_ONE = lambda number: number >= 1

_POSITIVE_REAL = _real(_POSITIVE, "greater than 0")
_NON_NEGATIVE_REAL = _real(_NON_NEGATIVE, ">= 0")
_POSITIVE_WHOLE = _whole(_AT_LEAST_ONE, ">= 1")
_NON_NEGATIVE_WHOLE = _whole(_NON_NEGATIVE, ">= 0")

_DENOISER = _section(
    DenoiserWeights,
    {"model_id": _text, "sha256": _sha256, "format": _text, "path": _absolute_path},
)
_LORA_FILE = _section(LoraFile, {"model_id": _text, "sha256": _sha256, "strength": _POSITIVE_REAL, "path": _absolute_path})
_COMPONENT = _section(ComponentWeights, {"model_id": _text, "sha256": _sha256, "path": _absolute_path})

SECTIONS = {
    "weights": _section(Weights, {"denoiser": _DENOISER, "text_encoder": _COMPONENT, "vae": _COMPONENT}),
    "dataset": _section(
        Dataset,
        {
            "version_dir": _absolute_path,
            "trigger": _text,
            "class_word": _text,
            "caption_dropout": _real(lambda number: 0 <= number < 1, "in [0, 1)"),
            "flip": _flag,
        },
    ),
    "buckets": _section(
        Buckets,
        {
            "area": _POSITIVE_WHOLE,
            "step": _whole(lambda number: number > 0 and number % BUCKET_STEP_MULTIPLE == 0, f"> 0 and a multiple of {BUCKET_STEP_MULTIPLE}"),
            "upscale": _flag,
            "extra_areas": _list_of(_POSITIVE_WHOLE),
        },
        _check_extra_areas,
    ),
    "lora": _section(
        Lora,
        {
            "rank": _POSITIVE_WHOLE,
            "alpha": _POSITIVE_REAL,
            "targets": _exactly(DEFAULT_TARGETS),
            "anchor_weight": _NON_NEGATIVE_REAL,
            "rank_by_sigma": _POSITIVE_WHOLE,
            "kind": _choice(LORA_KINDS),
            "factor": _whole(lambda number: number == AUTO_FACTOR or number >= 2, f"{AUTO_FACTOR} or >= 2"),
            "compute": _choice(LORA_COMPUTES),
            "init": _section(Init, {"run_id": _text, "step": _POSITIVE_WHOLE, "sha256": _sha256, "path": _absolute_path}),
        },
        _check_lora,
    ),
    "noise": _section(
        Noise,
        {
            "sampler": _choice(NOISE_SAMPLERS),
            "logit_mean": _real(),
            "logit_std": _POSITIVE_REAL,
            "cutoff": _real(lambda number: 0 < number <= 1, "in (0, 1]"),
            "uniform_ratio": _real(lambda number: 0 <= number <= 1, "in [0, 1]"),
            "grid_steps": _POSITIVE_WHOLE,
            "shift": _POSITIVE_REAL,
            "sigmas": _list_of(_real(lambda number: 0 < number <= 1, "in (0, 1]")),
        },
        _check_noise,
    ),
    "optimizer": _section(
        OptimizerConfig,
        {
            "name": _choice(OPTIMIZER_NAMES),
            "lr": _POSITIVE_REAL,
            "weight_decay": _NON_NEGATIVE_REAL,
            "scheduler": _choice(SCHEDULERS),
            "warmup_steps": _NON_NEGATIVE_WHOLE,
        },
    ),
    "training": _section(
        Training,
        {
            "batch_size": _POSITIVE_WHOLE,
            "grad_accumulation": _POSITIVE_WHOLE,
            "max_steps": _NON_NEGATIVE_WHOLE,
            "max_hours": _NON_NEGATIVE_REAL,
            "precision": _exactly(BF16),
            "loss_mask": _real(lambda number: 0 <= number <= 1, "in [0, 1]"),
            "face_loss": _real(lambda number: 0 <= number <= 1, "in [0, 1]"),
            "preservation": _NON_NEGATIVE_REAL,
            "preservation_every": _POSITIVE_WHOLE,
            "preservation_area": _POSITIVE_WHOLE,
            "training_lora": _LORA_FILE,
            "ema_decay": _real(lambda number: 0 <= number < 1, "in [0, 1)"),
        },
        _check_limits,
    ),
    "memory_preset": _section(
        MemoryPreset,
        {
            "id": _text,
            "vram_gb": _vram,
            "ram_gb_min": _NON_NEGATIVE_REAL,
            "gradient_checkpointing": _choice(CHECKPOINTING_MODES),
            "offloaded_blocks": _NON_NEGATIVE_WHOLE,
            "measured": _measured,
            "text_encoder_on_cpu": _flag,
            "decode_on_cpu": _flag,
            "compile": _choice(COMPILE_MODES),
            "unchecked_blocks": _NON_NEGATIVE_WHOLE,
            "text_encoder_gpu_min_free_mib": _POSITIVE_WHOLE,
        },
    ),
    "checkpoints": _section(Checkpoints, {"every_steps": _POSITIVE_WHOLE, "keep_optimizer": _flag}),
    "samples": _section(
        Samples,
        {
            "every_steps": _NON_NEGATIVE_WHOLE,
            "steps": _POSITIVE_WHOLE,
            "cfg": _real(lambda number: number >= 1, ">= 1"),
            "shift": _POSITIVE_REAL,
            "prompts": _list_of(_text),
            "seeds": _list_of(_NON_NEGATIVE_WHOLE),
            "profile": _text,
            "at_start": _flag,
            "side": _POSITIVE_WHOLE,
            "speed_lora": _LORA_FILE,
        },
        _check_sample_pairs,
    ),
}

ROOT_RULES = {
    "schema": _whole(),
    "run_id": _text,
    "seed": _NON_NEGATIVE_WHOLE,
    "family": _text,
    **SECTIONS,
    "cache_dir": _absolute_path,
}


def _read_yaml(path):
    try:
        text = Path(path).read_text(encoding="utf-8")
        return yaml.safe_load(text)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        raise EngineError("config", f"cannot read the config file {path}: {error}", {"path": str(path)}) from error


def load_config(path):
    raw = _read_yaml(path)
    if not isinstance(raw, dict):
        raise EngineError("config", f"the config file {path} must hold a mapping at its top level", {"path": str(path)})
    if "schema" in raw:
        schema = ROOT_RULES["schema"](raw["schema"], "schema")
        if schema != CONFIG_SCHEMA:
            _fail("schema", f"schema {schema} is not supported, this engine reads schema {CONFIG_SCHEMA}")
    return _section(RunConfig, ROOT_RULES)(raw, "")
