from ..config import INT8_CONVROT
from ..core_versions import VALIDATED_CORE_VERSIONS
from . import Footprint, flux3_klein_io, register
from .flow import LOGIT_NORMAL, FlowAdapter, fused_target, load_test_recipe, short_run_preset, short_run_profiles
from .flux3_klein_io import FUSED_QKV, SPLIT_QKV

PRESET_ID = "01M506YWDFE0W3R42YPDXWRZYW"
PRESET_NAME = "FLUX 3 Klein (experimental)"
SAMPLE_SHIFT = 6.93
TEMPLATE_TOKENS = 8
TEXT_PADDING = 80


@register
class Flux3KleinAdapter(FlowAdapter):
    io = flux3_klein_io
    family = "flux3_klein"
    label = "FLUX 3 Image Klein Base"
    architecture = "flux-3-image-klein"
    adapter_version = "1"
    validated_core_versions = VALIDATED_CORE_VERSIONS[family]
    footprint = Footprint(
        latent_channels=128, latent_factor=16, latent_bytes=4, text_width=20480, text_bytes=4,
        template_tokens=TEMPLATE_TOKENS + TEXT_PADDING - 1,
    )
    noise = {**LOGIT_NORMAL, "shift": SAMPLE_SHIFT}
    likeness_tried = True
    kept_block_mib = 690
    sample_profiles = short_run_profiles(3.5, SAMPLE_SHIFT, faithful=(50, 91.7), fast=(25, 53.9))
    memory_presets = (
        short_run_preset("flux3-klein-int8-12gb", INT8_CONVROT, weights_mib=5538, idle_mib=1035, driver_peak_mib=9134, steps_per_second=[0.461, 0.484]),
    )
    load_test = load_test_recipe(PRESET_ID, PRESET_NAME, speed_profile="custom", cfg=3.5)

    def paths(self, blocks, index, has):
        parent = f"{blocks}.{index}"
        attention = (FUSED_QKV,) if has(f"{parent}.{FUSED_QKV}") else SPLIT_QKV
        return [*(f"{parent}.{name}" for name in attention), *super().paths(blocks, index, has)]

    def target_for(self, owner, parent, name, widths):
        if name == FUSED_QKV:
            return fused_target(owner, parent, name, widths, SPLIT_QKV)
        return super().target_for(owner, parent, name, widths)
