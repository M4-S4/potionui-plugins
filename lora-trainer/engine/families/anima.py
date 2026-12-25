import torch

from ..config import BF16
from ..core_versions import VALIDATED_CORE_VERSIONS
from . import Footprint, anima_io, register
from .flow import LOGIT_NORMAL, FlowAdapter, load_test_recipe, short_run_preset, short_run_profiles

PRESET_ID = "01KX5GRNWFC9S2F6T15155H41C"
PRESET_NAME = "Anima"
SAMPLE_CFG = 4.5
SAMPLE_SHIFT = 3.0

GENTLE_SETTINGS = {"learning_rate": 2e-5, "max_steps": 2100}


@register
class AnimaAdapter(FlowAdapter):
    io = anima_io
    family = "anima"
    label = "Anima Base"
    architecture = "anima"
    settings = "config"
    adapter_version = "1"
    validated_core_versions = VALIDATED_CORE_VERSIONS[family]
    footprint = Footprint(
        latent_channels=16, latent_factor=8, latent_bytes=4, text_width=1024, text_bytes=4, template_tokens=1,
    )
    noise = dict(LOGIT_NORMAL)
    likeness_tried = True
    kept_block_mib = 450
    sample_profiles = short_run_profiles(SAMPLE_CFG, SAMPLE_SHIFT, faithful=(30, 39.8), fast=(15, 31.7))
    memory_presets = (
        short_run_preset("anima-bf16-12gb", BF16, weights_mib=3988, idle_mib=1481, driver_peak_mib=7286, steps_per_second=[1.005, 1.022]),
    )
    caption_style = "tags"
    recipe_settings = {recipe: GENTLE_SETTINGS for recipe in ("style", "object")}
    load_test = load_test_recipe(PRESET_ID, PRESET_NAME, cfg=4.5)

    def forward(self, module, x, sigma, cond):
        return torch.cat([
            module(x[index:index + 1].unsqueeze(2), sigma[index:index + 1], row["context"][None], t5xxl_ids=row["tokens"][None]).squeeze(2)
            for index, row in enumerate(cond.rows())
        ])
