from ..config import BF16, INT8_CONVROT, NOISE_SAMPLER
from ..core_versions import VALIDATED_CORE_VERSIONS
from . import Footprint, register
from .flow import FlowAdapter, forward_without_padding, load_test_recipe

BLOCKS = "blocks"
TEXT_LAYERS = 12
PRESET_ID = "4TK1KBQZ2XMB8ME0PTMXS1YJQP"
PRESET_NAME = "Krea-2"
SAMPLE_CFG = 4.0
SHIFT_AT_1024 = 2.47


@register
class Krea2Adapter(FlowAdapter):
    family = "krea2"
    label = "Krea 2 Raw"
    architecture = "krea-2"
    block_lists = (BLOCKS,)
    settings = "config"
    channels = "channels"
    adapter_version = "1"
    validated_core_versions = VALIDATED_CORE_VERSIONS.get(family, ())
    footprint = Footprint(
        latent_channels=16, latent_factor=8, latent_bytes=4, text_width=TEXT_LAYERS * 2560, text_bytes=4, template_tokens=5,
    )
    noise = {
        "sampler": NOISE_SAMPLER, "logit_mean": 0.0, "logit_std": 1.0, "cutoff": 1.0, "uniform_ratio": 0.0,
        "grid_steps": 1000, "shift": SHIFT_AT_1024,
    }
    sample_profiles = {
        "faithful": {"steps": 52, "cfg": SAMPLE_CFG, "shift": SHIFT_AT_1024},
        "fast": {"steps": 26, "cfg": SAMPLE_CFG, "shift": SHIFT_AT_1024},
    }
    bucket_step = 64
    resolutions = (512, 768, 1024)
    caption_style = "prose"
    precision = BF16
    formats = (INT8_CONVROT, BF16)
    memory_presets = ()
    load_test = load_test_recipe(PRESET_ID, PRESET_NAME, speed_profile="base", cfg=SAMPLE_CFG)
    preset_fields = {"text_encoder": "text_encoder", "vae": "vae"}

    @property
    def io(self):
        from . import krea2_io

        return krea2_io

    def projections(self, blocks, index, has):
        for name in ("wq", "wk", "wv", "gate", "wo"):
            yield f"{blocks}.{index}.attn", name
        for name in ("gate", "up", "down"):
            yield f"{blocks}.{index}.mlp", name

    def forward(self, module, x, sigma, cond):
        return forward_without_padding(module, x, sigma, cond)
