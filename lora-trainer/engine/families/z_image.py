from ..config import BF16, INT8_CONVROT, NOISE_SAMPLER
from ..core_versions import VALIDATED_CORE_VERSIONS
from . import Footprint, register
from .flow import FlowAdapter, forward_without_padding, load_test_recipe

BLOCK_LISTS = ("noise_refiner", "context_refiner", "layers")
PRESET_ID = "01KX5GS4P8HHCB63FY8SA7QSBH"
PRESET_NAME = "Z-Image"
SAMPLE_SHIFT = 3.0


@register
class ZImageAdapter(FlowAdapter):
    family = "z_image"
    label = "Z-Image Base"
    architecture = "z-image"
    block_lists = BLOCK_LISTS
    adapter_version = "1"
    validated_core_versions = VALIDATED_CORE_VERSIONS.get(family, ())
    footprint = Footprint(
        latent_channels=16, latent_factor=8, latent_bytes=4, text_width=2560, text_bytes=4, template_tokens=8,
    )
    noise = {
        "sampler": NOISE_SAMPLER, "logit_mean": 0.0, "logit_std": 1.0, "cutoff": 1.0, "uniform_ratio": 0.0,
        "grid_steps": 1000, "shift": 2.0,
    }
    sample_profiles = {
        "faithful": {"steps": 30, "cfg": 4.0, "shift": SAMPLE_SHIFT},
        "fast": {"steps": 15, "cfg": 4.0, "shift": SAMPLE_SHIFT},
    }
    bucket_step = 64
    resolutions = (512, 768, 1024)
    caption_style = "prose"
    precision = BF16
    formats = (INT8_CONVROT, BF16)
    memory_presets = ()
    load_test = load_test_recipe(PRESET_ID, PRESET_NAME, speed_profile="custom", cfg=4.0)
    preset_fields = {"text_encoder": "text_encoder", "vae": "vae"}

    @property
    def io(self):
        from . import z_image_io

        return z_image_io

    def projections(self, blocks, index, has):
        for name in ("qkv", "out"):
            yield f"{blocks}.{index}.attention", name
        for name in ("w1", "w2", "w3"):
            yield f"{blocks}.{index}.feed_forward", name

    def forward(self, module, x, sigma, cond):
        return forward_without_padding(module, x, sigma, cond)
