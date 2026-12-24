import torch

from ..config import ALL_BLOCKS, BF16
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
        "faithful": {
            "steps": 30, "cfg": SAMPLE_CFG, "shift": SAMPLE_SHIFT,
            "measured": {"seconds_per_image": 39.8, "date": "2026-12-24", "card_gb": 12, "side": 1024},
        },
        "fast": {
            "steps": 15, "cfg": SAMPLE_CFG, "shift": SAMPLE_SHIFT,
            "measured": {"seconds_per_image": 31.7, "date": "2026-12-24", "card_gb": 12, "side": 1024},
        },
    }
    memory_presets = (
        {
            "id": "anima-bf16-12gb", "format": BF16, "vram_gb": [11.5, 16], "ram_gb_min": 24,
            "gradient_checkpointing": ALL_BLOCKS, "offloaded_blocks": 0, "text_encoder_on_cpu": True, "decode_on_cpu": True,
            "compile": "blocks", "lora_compute": "model",
            "measured": {
                "date": "2026-12-24", "card_gb": 12, "pixels": 1048576, "driver_peak_mib": 7286, "render_peak_mib": 7286,
                "idle_mib": 1481, "weights_mib": 3988, "steps_per_second": [1.005, 1.022],
            },
        },
    )
    caption_style = "tags"
    load_test = load_test_recipe(PRESET_ID, PRESET_NAME, cfg=4.5)

    def forward(self, module, x, sigma, cond):
        return torch.cat([
            module(x[index:index + 1].unsqueeze(2), sigma[index:index + 1], row["context"][None], t5xxl_ids=row["tokens"][None]).squeeze(2)
            for index, row in enumerate(cond.rows())
        ])
