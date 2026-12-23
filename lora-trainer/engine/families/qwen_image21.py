from ..core_versions import VALIDATED_CORE_VERSIONS
from . import Footprint, qwen_image21_io, register
from .flow import LOGIT_NORMAL, FlowAdapter, load_test_recipe

PRESET_ID = "01M31Y6WNM07EHAXXCDV1QVJVX"
PRESET_NAME = "Qwen-Image-2.1"
SAMPLE_CFG = 4.0
SAMPLE_SHIFT = 2.0


@register
class QwenImage21Adapter(FlowAdapter):
    io = qwen_image21_io
    family = "qwen_image21"
    label = "Qwen-Image 2.1"
    architecture = "qwen-image-2.1"
    settings = "config"
    adapter_version = "1"
    validated_core_versions = VALIDATED_CORE_VERSIONS[family]
    footprint = Footprint(
        latent_channels=64, latent_factor=16, latent_bytes=4, text_width=4096, text_bytes=4, template_tokens=8,
    )
    noise = {**LOGIT_NORMAL, "shift": 2.2}
    sample_profiles = {
        "faithful": {"steps": 40, "cfg": SAMPLE_CFG, "shift": SAMPLE_SHIFT},
        "fast": {"steps": 20, "cfg": SAMPLE_CFG, "shift": SAMPLE_SHIFT},
    }
    load_test = load_test_recipe(PRESET_ID, PRESET_NAME, speed_profile="custom", cfg=SAMPLE_CFG)
