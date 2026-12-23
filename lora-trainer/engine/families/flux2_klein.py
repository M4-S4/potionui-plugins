from ..config import BF16, NOISE_SAMPLER
from ..core_versions import VALIDATED_CORE_VERSIONS
from . import Footprint, register
from .flow import FlowAdapter, load_test_recipe

DOUBLE = "double_blocks"
SINGLE = "single_blocks"
STREAMS = ("img", "txt")
PRESET_ID = "01KX46YCC5RB5EGYY38SBMVKR5"
PRESET_NAME = "Flux2"
FAITHFUL_SHIFT = 7.56
FAST_SHIFT = 8.75


def double_paths(index):
    for stream in STREAMS:
        yield f"{DOUBLE}.{index}.{stream}_attn", "qkv"
        yield f"{DOUBLE}.{index}.{stream}_attn", "proj"
        yield f"{DOUBLE}.{index}.{stream}_mlp", "0"
        yield f"{DOUBLE}.{index}.{stream}_mlp", "2"


def single_paths(index):
    yield f"{SINGLE}.{index}", "linear1"
    yield f"{SINGLE}.{index}", "linear2"


@register
class Flux2KleinAdapter(FlowAdapter):
    family = "flux2_klein"
    label = "FLUX.2 Klein 4B"
    architecture = "flux-2-klein-4b"
    block_lists = (DOUBLE, SINGLE)
    adapter_version = "1"
    validated_core_versions = VALIDATED_CORE_VERSIONS.get(family, ())
    footprint = Footprint(
        latent_channels=128, latent_factor=16, latent_bytes=4, text_width=7680, text_bytes=4, template_tokens=14,
    )
    noise = {
        "sampler": NOISE_SAMPLER, "logit_mean": 0.0, "logit_std": 1.0, "cutoff": 1.0, "uniform_ratio": 0.0,
        "grid_steps": 1000, "shift": 1.0,
    }
    sample_profiles = {
        "faithful": {"steps": 50, "cfg": 4.0, "shift": FAITHFUL_SHIFT},
        "fast": {"steps": 25, "cfg": 4.0, "shift": FAST_SHIFT},
    }
    bucket_step = 64
    resolutions = (512, 768, 1024)
    caption_style = "prose"
    precision = BF16
    formats = (BF16,)
    memory_presets = ()
    load_test = load_test_recipe(PRESET_ID, PRESET_NAME)
    preset_fields = {"text_encoder": "text_encoder", "vae": "vae"}

    @property
    def io(self):
        from . import flux2_klein_io

        return flux2_klein_io

    def projections(self, blocks, index, has):
        return double_paths(index) if blocks == DOUBLE else single_paths(index)
