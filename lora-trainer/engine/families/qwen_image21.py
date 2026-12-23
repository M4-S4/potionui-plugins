from ..config import BF16, INT8_CONVROT, NOISE_SAMPLER
from ..core_versions import VALIDATED_CORE_VERSIONS
from . import Footprint, register
from .flow import FlowAdapter, forward_without_padding, load_test_recipe

BLOCKS = "transformer_blocks"
PRESET_ID = "01M31Y6WNM07EHAXXCDV1QVJVX"
PRESET_NAME = "Qwen-Image-2.1"
SAMPLE_CFG = 4.0
SAMPLE_SHIFT = 2.0


@register
class QwenImage21Adapter(FlowAdapter):
    family = "qwen_image21"
    label = "Qwen-Image 2.1"
    architecture = "qwen-image-2.1"
    block_lists = (BLOCKS,)
    settings = "config"
    adapter_version = "1"
    validated_core_versions = VALIDATED_CORE_VERSIONS.get(family, ())
    footprint = Footprint(
        latent_channels=64, latent_factor=16, latent_bytes=4, text_width=4096, text_bytes=4, template_tokens=8,
    )
    noise = {
        "sampler": NOISE_SAMPLER, "logit_mean": 0.0, "logit_std": 1.0, "cutoff": 1.0, "uniform_ratio": 0.0,
        "grid_steps": 1000, "shift": 2.2,
    }
    sample_profiles = {
        "faithful": {"steps": 40, "cfg": SAMPLE_CFG, "shift": SAMPLE_SHIFT},
        "fast": {"steps": 20, "cfg": SAMPLE_CFG, "shift": SAMPLE_SHIFT},
    }
    bucket_step = 64
    resolutions = (512, 768, 1024)
    caption_style = "prose"
    precision = BF16
    formats = (INT8_CONVROT, BF16)
    memory_presets = ()
    load_test = load_test_recipe(PRESET_ID, PRESET_NAME, speed_profile="custom", cfg=SAMPLE_CFG)
    preset_fields = {"text_encoder": "text_encoder", "vae": "vae"}

    @property
    def io(self):
        from . import qwen_image21_io

        return qwen_image21_io

    def projections(self, blocks, index, has):
        for name in ("to_q", "to_k", "to_v"):
            yield f"{blocks}.{index}.attn", name
        yield f"{blocks}.{index}.attn.to_out", "0"
        for name in ("gate_up", "out"):
            yield f"{blocks}.{index}.img_mlp", name

    def forward(self, module, x, sigma, cond):
        return forward_without_padding(module, x, sigma, cond)
