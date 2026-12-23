import torch

from ..config import BF16, INT8_CONVROT, NOISE_SAMPLER
from ..core_versions import VALIDATED_CORE_VERSIONS
from . import Footprint, LoadTestRecipe, register
from .flow import FlowAdapter

BLOCK_LISTS = ("noise_refiner", "context_refiner", "layers")
PRESET_ID = "01KX5GS4P8HHCB63FY8SA7QSBH"
PRESET_NAME = "Z-Image"
LOAD_TEST_MODE = "txt2img"
LOAD_TEST_STEPS = 4
LOAD_TEST_CFG = 4.0
LOAD_TEST_SPEED_PROFILE = "custom"
LOAD_TEST_RESOLUTION = "512x512"
LOAD_TEST_STRENGTH = 1.0
MODEL_REF = "model:{}"
SAMPLE_SHIFT = 3.0


def load_test_form(denoiser, text_encoder, vae, lora):
    return {
        "speed_profile": LOAD_TEST_SPEED_PROFILE,
        "steps": LOAD_TEST_STEPS,
        "cfg": LOAD_TEST_CFG,
        "resolution": LOAD_TEST_RESOLUTION,
        "diffusion_model": MODEL_REF.format(denoiser),
        "text_encoder": MODEL_REF.format(text_encoder),
        "vae": MODEL_REF.format(vae),
        "loras": [{"model": MODEL_REF.format(lora), "strength": LOAD_TEST_STRENGTH}],
    }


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
    load_test = LoadTestRecipe(PRESET_ID, PRESET_NAME, LOAD_TEST_MODE, load_test_form)
    preset_fields = {"text_encoder": "text_encoder", "vae": "vae"}

    @property
    def io(self):
        from . import z_image_io

        return z_image_io

    def projections(self, blocks, index):
        for name in ("qkv", "out"):
            yield f"{blocks}.{index}.attention", name
        for name in ("w1", "w2", "w3"):
            yield f"{blocks}.{index}.feed_forward", name

    def forward(self, module, x, sigma, cond):
        lengths = cond.mask.sum(dim=1).tolist()
        if len(set(lengths)) == 1:
            return module(x, sigma, cond.context[:, :lengths[0]])
        return torch.cat([
            module(x[row:row + 1], sigma[row:row + 1], cond.context[row:row + 1, :length]) for row, length in enumerate(lengths)
        ])
