from ..config import INT8_CONVROT
from ..core_versions import VALIDATED_CORE_VERSIONS
from . import Footprint, krea2_io, register
from .flow import LOGIT_NORMAL, FlowAdapter, load_test_recipe, short_run_profiles

TEXT_LAYERS = 12
PRESET_ID = "4TK1KBQZ2XMB8ME0PTMXS1YJQP"
PRESET_NAME = "Krea-2"
SAMPLE_CFG = 4.0
SHIFT_AT_1024 = 2.47


@register
class Krea2Adapter(FlowAdapter):
    io = krea2_io
    family = "krea2"
    label = "Krea 2 Raw"
    architecture = "krea-2"
    settings = "config"
    channels = "channels"
    adapter_version = "1"
    validated_core_versions = VALIDATED_CORE_VERSIONS[family]
    footprint = Footprint(
        latent_channels=16, latent_factor=8, latent_bytes=4, text_width=TEXT_LAYERS * 2560, text_bytes=4, template_tokens=5,
    )
    noise = {**LOGIT_NORMAL, "shift": SHIFT_AT_1024}
    sample_profiles = {
        **short_run_profiles(SAMPLE_CFG, SHIFT_AT_1024, faithful=(52, 271.7)),
        "fast": {"steps": 26, "cfg": SAMPLE_CFG, "shift": SHIFT_AT_1024},
    }
    offloaded_speeds = {INT8_CONVROT: [0.124]}
    working_mib = 4500
    kept_block_mib = 1350
    load_test = load_test_recipe(PRESET_ID, PRESET_NAME, speed_profile="base", cfg=SAMPLE_CFG)
