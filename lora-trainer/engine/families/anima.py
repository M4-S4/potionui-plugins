import torch

from ..config import BF16, INT8_CONVROT, NOISE_SAMPLER
from ..core_versions import VALIDATED_CORE_VERSIONS
from . import Footprint, register
from .flow import FlowAdapter, load_test_recipe

BLOCKS = "blocks"
PRESET_ID = "01KX5GRNWFC9S2F6T15155H41C"
PRESET_NAME = "Anima"
SAMPLE_CFG = 4.5
SAMPLE_SHIFT = 3.0


@register
class AnimaAdapter(FlowAdapter):
    family = "anima"
    label = "Anima Base"
    architecture = "anima"
    block_lists = (BLOCKS,)
    settings = "config"
    adapter_version = "1"
    validated_core_versions = VALIDATED_CORE_VERSIONS.get(family, ())
    footprint = Footprint(
        latent_channels=16, latent_factor=8, latent_bytes=4, text_width=1024, text_bytes=4, template_tokens=1,
    )
    noise = {
        "sampler": NOISE_SAMPLER, "logit_mean": 0.0, "logit_std": 1.0, "cutoff": 1.0, "uniform_ratio": 0.0,
        "grid_steps": 1000, "shift": 1.0,
    }
    sample_profiles = {
        "faithful": {"steps": 30, "cfg": SAMPLE_CFG, "shift": SAMPLE_SHIFT},
        "fast": {"steps": 15, "cfg": SAMPLE_CFG, "shift": SAMPLE_SHIFT},
    }
    bucket_step = 64
    resolutions = (512, 768, 1024)
    caption_style = "tags"
    precision = BF16
    formats = (INT8_CONVROT, BF16)
    memory_presets = ()
    load_test = load_test_recipe(PRESET_ID, PRESET_NAME, cfg=4.5)
    preset_fields = {"text_encoder": "text_encoder", "vae": "vae"}

    @property
    def io(self):
        from . import anima_io

        return anima_io

    def projections(self, blocks, index, has):
        for attention in ("self_attn", "cross_attn"):
            for name in ("q_proj", "k_proj", "v_proj", "output_proj"):
                yield f"{blocks}.{index}.{attention}", name
        for name in ("layer1", "layer2"):
            yield f"{blocks}.{index}.mlp", name

    def forward(self, module, x, sigma, cond):
        return torch.cat([
            module(x[index:index + 1].unsqueeze(2), sigma[index:index + 1], row["context"][None], t5xxl_ids=row["tokens"][None]).squeeze(2)
            for index, row in enumerate(cond.rows())
        ])
