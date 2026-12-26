import math

import torch

from ..config import INT8_CONVROT
from ..core_versions import VALIDATED_CORE_VERSIONS
from . import Footprint, ideogram4_io, register
from .flow import LOGIT_NORMAL, TRAJECTORY_DTYPE, FlowAdapter, load_test_recipe, short_run_profiles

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
    io = ideogram4_io
    family = "ideogram4"
    label = "Ideogram 4.6"
    architecture = "ideogram-4.6"
    adapter_version = "1"
    validated_core_versions = VALIDATED_CORE_VERSIONS[family]
    footprint = Footprint(
        latent_channels=128, latent_factor=16, latent_bytes=4, text_width=TEXT_LAYERS * 4096, text_bytes=2, template_tokens=8,
    )
    noise = {**LOGIT_NORMAL, "logit_mean": -1.0}
    likeness_tried = True
    sample_profiles = short_run_profiles(1.0, 1.0, faithful=(12, 40.2))
    offloaded_speeds = {INT8_CONVROT: [0.194, 0.199]}
    working_mib = 4700
    kept_block_mib = 1260
    caption_style = "json"
    load_test = load_test_recipe(PRESET_ID, PRESET_NAME, steps=None)

    def schedule(self, steps, shift, shape):
        mean = SCHEDULE_MEAN + SCHEDULE_SIZE_WEIGHT * math.log(shape[-2] * shape[-1] / SCHEDULE_KNOWN_TOKENS)
        quantiles = torch.special.ndtri(torch.linspace(0.0, 1.0, steps + 1, dtype=torch.float64))
        low, high = (torch.sigmoid(torch.tensor(0.5 * bound, dtype=torch.float64)) for bound in SCHEDULE_LOG_SNR)
        return torch.sigmoid(mean + SCHEDULE_STD * quantiles).clamp(low, high).flip(0).to(TRAJECTORY_DTYPE)
