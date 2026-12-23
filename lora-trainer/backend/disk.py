import math
import shutil
from dataclasses import dataclass, fields
from pathlib import Path
from types import SimpleNamespace

FLOAT32_BYTES = 4
SAFETENSORS_PREFIX_BYTES = 8
SAFETENSORS_ENTRY_BYTES = 128
CACHE_FILE_BYTES = 256
TORCH_SAVE_FIXED_BYTES = 1024
TORCH_SAVE_TENSOR_BYTES = 512
OPTIMIZER_STATE_TENSORS = 3
OPTIMIZER_STATE_VALUES = {
    "adamw": lambda rows, columns: 2 * rows * columns + 1,
    "adafactor": lambda rows, columns: rows + columns + 1,
}
TRAINER_STATE_FIXED_BYTES = 32768
TRAINER_STATE_ITEM_BYTES = 16
RGB_CHANNELS = 3
PNG_FIXED_BYTES = 1024
PNG_MARGIN_DIVISOR = 100
LOG_FIXED_BYTES = 16384
LOG_STEP_BYTES = 1024


@dataclass(frozen=True)
class Estimate:
    text_cache: int
    latent_cache: int
    checkpoints: int
    samples: int
    logs: int

    @property
    def total(self) -> int:
        return sum(getattr(self, part.name) for part in fields(self))


def _engine():
    if __name__.count(".") >= 2:
        from ..engine import loop, lora, sampling
    else:
        from engine import loop, lora, sampling
    return SimpleNamespace(loop=loop, lora=lora, sampling=sampling)


def _matrices(targets, rank):
    for target in targets:
        for _stem in target.stems:
            yield rank, target.in_features
            yield target.out_features // len(target.stems), rank


def lora_file_bytes(targets, rank) -> int:
    lora = _engine().lora
    suffixes = (lora.DOWN_SUFFIX, lora.UP_SUFFIX, lora.ALPHA_SUFFIX)
    keys = [f"{stem}.{suffix}" for target in targets for stem in target.stems for suffix in suffixes]
    values = sum(rows * columns for rows, columns in _matrices(targets, rank)) + sum(len(target.stems) for target in targets)
    return SAFETENSORS_PREFIX_BYTES + sum(len(key) + SAFETENSORS_ENTRY_BYTES for key in keys) + FLOAT32_BYTES * values


def optimizer_file_bytes(targets, rank, optimizer_name) -> int:
    count = OPTIMIZER_STATE_VALUES[optimizer_name]
    total = TORCH_SAVE_FIXED_BYTES
    for rows, columns in _matrices(targets, rank):
        total += OPTIMIZER_STATE_TENSORS * TORCH_SAVE_TENSOR_BYTES + FLOAT32_BYTES * count(rows, columns)
    return total


def _png_bytes(side):
    raw = side * (side * RGB_CHANNELS + 1)
    return raw + raw // PNG_MARGIN_DIVISOR + PNG_FIXED_BYTES


def estimate_run_bytes(config, items, targets, footprint) -> Estimate:
    steps = config.training.max_steps
    if not steps:
        raise ValueError("the disk estimate needs a step limit: training.max_steps is 0")
    loop = _engine().loop
    captions = [text for item in items for text in (item.caption, *item.variants)]
    if config.training.preservation:
        captions += [loop.class_text(text, config.dataset.trigger) for text in captions]
    texts = dict.fromkeys(captions + [loop.UNCONDITIONAL] + list(config.samples.prompts))
    text_cache = sum(
        CACHE_FILE_BYTES + (footprint.template_tokens + len(text.encode("utf-8"))) * footprint.text_width * footprint.text_bytes
        for text in texts
    )
    flips = 2 if config.dataset.flip else 1
    factor = footprint.latent_factor
    latent_cache = flips * sum(
        CACHE_FILE_BYTES + footprint.latent_channels * (width // factor) * (height // factor) * footprint.latent_bytes
        for width, height in (item.bucket for item in items)
    )
    count = math.ceil(steps / config.checkpoints.every_steps)
    each = lora_file_bytes(targets, config.lora.rank) + TRAINER_STATE_FIXED_BYTES + TRAINER_STATE_ITEM_BYTES * len(items)
    kept = count if config.checkpoints.keep_optimizer else 1
    checkpoints = count * each + kept * optimizer_file_bytes(targets, config.lora.rank, config.optimizer.name)
    if config.lora.init is not None:
        checkpoints += lora_file_bytes(targets, config.lora.rank)
    samples = 0
    if config.samples.every_steps:
        renders = math.ceil(steps / config.samples.every_steps) + config.samples.at_start
        side = _engine().sampling.samples_side(config.buckets, config.samples)
        samples = renders * len(config.samples.prompts) * _png_bytes(side)
    return Estimate(text_cache, latent_cache, checkpoints, samples, LOG_FIXED_BYTES + LOG_STEP_BYTES * steps)


def used_bytes(folder) -> int:
    return sum(path.stat().st_size for path in Path(folder).rglob("*") if path.is_file())


def free_bytes(path) -> int:
    existing = Path(path)
    while not existing.exists():
        existing = existing.parent
    return shutil.disk_usage(existing).free
