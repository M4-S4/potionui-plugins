import math

import torch

from ..config import BF16, INT8_CONVROT, NOISE_SAMPLER
from ..core_versions import VALIDATED_CORE_VERSIONS
from . import Footprint, register
from .flow import TRAJECTORY_DTYPE, FlowAdapter, forward_without_padding, load_test_recipe

BLOCKS = "layers"
TEXT_LAYERS = 13
PRESET_NAME = "Ideogram 4.6"
PRESET_ID = "01M9DZWZJNKH64XTXPSHHZAVX1"
SCHEDULE_MEAN = 1.25
SCHEDULE_STD = 2.25
SCHEDULE_SIZE_WEIGHT = 0.25
SCHEDULE_KNOWN_TOKENS = 1024
SCHEDULE_LOG_SNR = (-15.0, 18.0)


@register
class Ideogram4Adapter(FlowAdapter):
    family = "ideogram4"
    label = "Ideogram 4.6"
    architecture = "ideogram-4.6"
    block_lists = (BLOCKS,)
    adapter_version = "1"
    validated_core_versions = VALIDATED_CORE_VERSIONS.get(family, ())
    footprint = Footprint(
        latent_channels=128, latent_factor=16, latent_bytes=4, text_width=TEXT_LAYERS * 4096, text_bytes=2, template_tokens=8,
    )
    noise = {
        "sampler": NOISE_SAMPLER, "logit_mean": 1.0, "logit_std": 1.0, "cutoff": 1.0, "uniform_ratio": 0.0,
        "grid_steps": 1000, "shift": 1.0,
    }
    sample_profiles = {"faithful": {"steps": 12, "cfg": 1.0, "shift": 1.0}}
    bucket_step = 64
    resolutions = (512, 768, 1024)
    caption_style = "json"
    precision = BF16
    formats = (INT8_CONVROT, BF16)
    memory_presets = ()
    load_test = load_test_recipe(PRESET_ID, PRESET_NAME, steps=None)
    preset_fields = {"text_encoder": "text_encoder", "vae": "vae"}

    @property
    def io(self):
        from . import ideogram4_io

        return ideogram4_io

    def projections(self, blocks, index, has):
        for name in ("qkv", "o"):
            yield f"{blocks}.{index}.attention", name
        for name in ("w1", "w2", "w3"):
            yield f"{blocks}.{index}.feed_forward", name

    def schedule(self, steps, shift, shape):
        mean = SCHEDULE_MEAN + SCHEDULE_SIZE_WEIGHT * math.log(shape[-2] * shape[-1] / SCHEDULE_KNOWN_TOKENS)
        quantiles = torch.special.ndtri(torch.linspace(0.0, 1.0, steps + 1, dtype=torch.float64))
        low, high = (torch.sigmoid(torch.tensor(0.5 * bound, dtype=torch.float64)) for bound in SCHEDULE_LOG_SNR)
        return torch.sigmoid(mean + SCHEDULE_STD * quantiles).clamp(low, high).flip(0).to(TRAJECTORY_DTYPE)

    def forward(self, module, x, sigma, cond):
        return forward_without_padding(module, x, sigma, cond)
