import importlib
import sys
import zlib
from pathlib import Path

import pytest
import torch

from src.platform.runtime.native.arch.moss_image.model import MossImage
from src.platform.runtime.native.kernels import pick_operations

REPO_ROOT = Path(__file__).absolute().parents[3]
PLUGIN_ID = "lora-trainer"
PLUGIN_ROOTS = [REPO_ROOT / "content" / "plugins" / kind / PLUGIN_ID for kind in ("local", "marketplace")]
PLUGIN_ROOT = next((root for root in PLUGIN_ROOTS if (root / "manifest.yml").is_file()), PLUGIN_ROOTS[0])
PACKAGES = ("engine", "backend", "hooks")

DIM, HEADS, FFN, DEPTH, TEXT_DIM, FREQ, CHANNELS = 64, 2, 96, 3, 48, 32, 16
TINY_MOSS_CONFIG = {
    "image_model": "moss_image", "hidden_size": DIM, "head_dim": DIM // HEADS, "num_heads": HEADS,
    "ffn_dim": FFN, "depth": DEPTH, "context_in_dim": TEXT_DIM, "in_channels": CHANNELS,
    "freq_dim": FREQ, "rope_base": 10000.0,
}
PUBLISHED_DEPTH = 42
PUBLISHED_MOSS_CONFIG = {
    **TINY_MOSS_CONFIG, "hidden_size": 3072, "head_dim": 128, "num_heads": 24, "ffn_dim": 8192,
    "depth": PUBLISHED_DEPTH, "context_in_dim": 4096, "in_channels": 128, "freq_dim": 256,
}


def forget_plugin_modules():
    for name in list(sys.modules):
        if name.split(".", 1)[0] in PACKAGES:
            del sys.modules[name]


@pytest.fixture
def engine():
    path = list(sys.path)
    forget_plugin_modules()
    sys.path.insert(0, str(PLUGIN_ROOT))
    importlib.invalidate_caches()
    try:
        yield importlib.import_module("engine")
    finally:
        forget_plugin_modules()
        sys.path[:] = path


def tiny_moss(seed=0, dtype=torch.float32):
    model = MossImage.from_config(TINY_MOSS_CONFIG, pick_operations(dtype, dtype))
    generator = torch.Generator().manual_seed(seed)
    with torch.no_grad():
        for name, parameter in model.named_parameters():
            if name.endswith("norm.weight") or ".norm1." in name or ".norm2." in name or "final_norm" in name:
                parameter.copy_(torch.rand(parameter.shape, generator=generator) + 0.5)
            else:
                parameter.copy_(torch.randn(parameter.shape, generator=generator) * 0.05)
    return model.to(dtype).eval().requires_grad_(False)


def published_size_moss():
    with torch.device("meta"):
        return MossImage.from_config(PUBLISHED_MOSS_CONFIG, pick_operations(torch.bfloat16, torch.bfloat16))


def tiny_inputs(seed=0, batch=1, height=4, width=4, length=5, dtype=torch.float32):
    generator = torch.Generator().manual_seed(seed)
    x = torch.randn(batch, CHANNELS, height, width, generator=generator).to(dtype)
    context = torch.randn(batch, length, TEXT_DIM, generator=generator).to(dtype)
    return x, context


SMALL_VOCABULARY = 32


def with_small_vocabulary(tokenizer):
    class Folded(tokenizer):
        def __call__(self, *args, **options):
            ids, *rest = super().__call__(*args, **options)
            return (ids % SMALL_VOCABULARY, *rest)

    return Folded


class LightEncoder:
    def __init__(self, *widths, tokens=None):
        self.widths = widths
        self.tokens = tokens

    def to(self, device):
        return self

    def encode(self, texts):
        (text,) = texts
        length = len(text.split()) + 1
        context = torch.randn(1, length, *self.widths, generator=torch.Generator().manual_seed(zlib.crc32(text.encode())))
        extra = {self.tokens: torch.arange(length, 0, -1)[None]} if self.tokens else {}
        return {"context": context, "attention_mask": torch.ones(1, length, dtype=torch.long), **extra}
