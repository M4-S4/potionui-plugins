from ..config import BF16, INT8_CONVROT, NOISE_SAMPLER
from ..core_versions import VALIDATED_CORE_VERSIONS
from ..lora import KIND_FUSED_QKV, Target
from . import Footprint, register
from .flow import FlowAdapter, forward_without_padding, load_test_recipe, stem

BLOCK_LISTS = ("content_mode_blocks.image", "txt_mode_blocks", "single_blocks")
FUSED_QKV = "qkv"
SPLIT_QKV = ("q_proj", "k_proj", "v_proj")
PROJECTIONS = ("mlp_in", "attn_out", "mlp_out")
PRESET_ID = "01M506YWDFE0W3R42YPDXWRZYW"
PRESET_NAME = "FLUX 3 Klein (experimental)"
SAMPLE_SHIFT = 6.93
TEMPLATE_TOKENS = 8
TEXT_PADDING = 80


@register
class Flux3KleinAdapter(FlowAdapter):
    family = "flux3_klein"
    label = "FLUX 3 Image Klein Base"
    architecture = "flux-3-image-klein"
    block_lists = BLOCK_LISTS
    adapter_version = "1"
    validated_core_versions = VALIDATED_CORE_VERSIONS.get(family, ())
    footprint = Footprint(
        latent_channels=128, latent_factor=16, latent_bytes=4, text_width=20480, text_bytes=4,
        template_tokens=TEMPLATE_TOKENS + TEXT_PADDING - 1,
    )
    noise = {
        "sampler": NOISE_SAMPLER, "logit_mean": 0.0, "logit_std": 1.0, "cutoff": 1.0, "uniform_ratio": 0.0,
        "grid_steps": 1000, "shift": SAMPLE_SHIFT,
    }
    sample_profiles = {
        "faithful": {"steps": 50, "cfg": 3.5, "shift": SAMPLE_SHIFT},
        "fast": {"steps": 25, "cfg": 3.5, "shift": SAMPLE_SHIFT},
    }
    bucket_step = 64
    resolutions = (512, 768, 1024)
    caption_style = "prose"
    precision = BF16
    formats = (INT8_CONVROT, BF16)
    memory_presets = ()
    load_test = load_test_recipe(PRESET_ID, PRESET_NAME, speed_profile="custom", cfg=3.5)
    preset_fields = {"text_encoder": "text_encoder", "vae": "vae"}

    @property
    def io(self):
        from . import flux3_klein_io

        return flux3_klein_io

    def projections(self, blocks, index, has):
        parent = f"{blocks}.{index}"
        for name in (*((FUSED_QKV,) if has(f"{parent}.{FUSED_QKV}") else SPLIT_QKV), *PROJECTIONS):
            yield parent, name

    def target_for(self, owner, parent, name, widths):
        if name != FUSED_QKV:
            return super().target_for(owner, parent, name, widths)
        return Target(owner, name, KIND_FUSED_QKV, *widths, tuple(stem(f"{parent}.{part}") for part in SPLIT_QKV))

    def forward(self, module, x, sigma, cond):
        return forward_without_padding(module, x, sigma, cond)
