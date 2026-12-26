from ..config import INT8_CONVROT
from ..core_versions import VALIDATED_CORE_VERSIONS
from . import Footprint, register, z_image_io
from .flow import LOGIT_NORMAL, FlowAdapter, load_test_recipe, short_run_preset, short_run_profiles

PRESET_ID = "01KX5GS4P8HHCB63FY8SA7QSBH"
PRESET_NAME = "Z-Image"
SAMPLE_SHIFT = 3.0


@register
class ZImageAdapter(FlowAdapter):
    io = z_image_io
    family = "z_image"
    label = "Z-Image Base"
    architecture = "z-image"
    adapter_version = "1"
    validated_core_versions = VALIDATED_CORE_VERSIONS[family]
    footprint = Footprint(
        latent_channels=16, latent_factor=8, latent_bytes=4, text_width=2560, text_bytes=4, template_tokens=8,
    )
    noise = {**LOGIT_NORMAL, "shift": 2.0}
    likeness_tried = True
    kept_block_mib = 1050
    sample_profiles = short_run_profiles(4.0, SAMPLE_SHIFT, faithful=(30, 73.1))
    memory_presets = (
        short_run_preset("z-image-int8-12gb", INT8_CONVROT, weights_mib=5914, idle_mib=1036, driver_peak_mib=10241, steps_per_second=[0.345, 0.352]),
    )
    load_test = load_test_recipe(PRESET_ID, PRESET_NAME, speed_profile="custom", cfg=4.0)
