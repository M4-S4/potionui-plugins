import torch

from ..core_versions import VALIDATED_CORE_VERSIONS
from . import Footprint, anima_io, register
from .flow import LOGIT_NORMAL, FlowAdapter, load_test_recipe

PRESET_ID = "01KX5GRNWFC9S2F6T15155H41C"
PRESET_NAME = "Anima"
SAMPLE_CFG = 4.5
SAMPLE_SHIFT = 3.0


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
    sample_profiles = {
        "faithful": {"steps": 30, "cfg": SAMPLE_CFG, "shift": SAMPLE_SHIFT},
        "fast": {"steps": 15, "cfg": SAMPLE_CFG, "shift": SAMPLE_SHIFT},
    }
    caption_style = "tags"
    load_test = load_test_recipe(PRESET_ID, PRESET_NAME, cfg=4.5)

    def forward(self, module, x, sigma, cond):
        return torch.cat([
            module(x[index:index + 1].unsqueeze(2), sigma[index:index + 1], row["context"][None], t5xxl_ids=row["tokens"][None]).squeeze(2)
            for index, row in enumerate(cond.rows())
        ])
