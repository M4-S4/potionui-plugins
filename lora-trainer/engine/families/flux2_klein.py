from ..config import ALL_BLOCKS, BF16, NOISE_SAMPLER
from ..core_versions import VALIDATED_CORE_VERSIONS
from . import Footprint, register
from .flow import FlowAdapter, load_test_recipe

DOUBLE = "double_blocks"
SINGLE = "single_blocks"
STREAMS = ("img", "txt")
PRESET_ID = "01KX46YCC5RB5EGYY38SBMVKR5"
PRESET_NAME = "Flux2"
TEXT_ENCODER_SHA256 = "6c671498573ac2f7a5501502ccce8d2b08ea6ca2f661c458e708f36b36edfc5a"
DISTILLED_FILE = "flux-2-klein-4b.safetensors"
DISTILLED_SHA256 = "ec3d4e733a771f61c052fb4856c48b336c55eaf2c65487c2a1faeb9bbda7a343"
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
    validated_core_versions = VALIDATED_CORE_VERSIONS[family]
    footprint = Footprint(
        latent_channels=128, latent_factor=16, latent_bytes=4, text_width=7680, text_bytes=4, template_tokens=14,
    )
    noise = {
        "sampler": NOISE_SAMPLER, "logit_mean": 0.0, "logit_std": 1.0, "cutoff": 1.0, "uniform_ratio": 0.0,
        "grid_steps": 1000, "shift": 1.0,
    }
    sample_profiles = {
        "faithful": {
            "steps": 50, "cfg": 4.0, "shift": FAITHFUL_SHIFT,
            "measured": {"seconds_per_image": 68.0, "date": "2026-12-23", "card_gb": 12, "side": 1024},
        },
        "fast": {
            "steps": 25, "cfg": 4.0, "shift": FAST_SHIFT,
            "measured": {"seconds_per_image": 43.0, "date": "2026-12-23", "card_gb": 12, "side": 1024},
        },
    }
    bucket_step = 64
    resolutions = (512, 768, 1024)
    caption_style = "prose"
    precision = BF16
    formats = (BF16,)
    memory_presets = (
        {
            "id": "klein-4b-bf16-12gb", "format": BF16, "vram_gb": [11.5, 16], "ram_gb_min": 24,
            "gradient_checkpointing": ALL_BLOCKS, "offloaded_blocks": 0, "text_encoder_on_cpu": True, "decode_on_cpu": True,
            "text_encoder_gpu_min_free_mib": 9200, "compile": "blocks", "lora_compute": "model",
            "measured": {
                "date": "2026-12-23", "card_gb": 12, "pixels": 1048576, "driver_peak_mib": 11306, "render_peak_mib": 11144,
                "idle_mib": 1494, "steps_per_second": [0.667, 0.673],
            },
        },
    )
    load_test = load_test_recipe(
        PRESET_ID, PRESET_NAME, denoiser_sha256=DISTILLED_SHA256, denoiser_file=DISTILLED_FILE, steps=8, resolution="1024x1024",
    )
    preset_fields = {"text_encoder": "text_encoder", "vae": "vae"}
    companion_sha256 = {"text_encoder": (TEXT_ENCODER_SHA256,)}
    recipe_settings = {"character": {"max_steps": 1200}}

    @property
    def io(self):
        from . import flux2_klein_io

        return flux2_klein_io

    def projections(self, blocks, index, has):
        return double_paths(index) if blocks == DOUBLE else single_paths(index)
