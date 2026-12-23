import torch

from ..config import BF16, INT8_CONVROT, NOISE_SAMPLER
from ..core_versions import VALIDATED_CORE_VERSIONS
from . import Footprint, register
from .flow import TRAJECTORY_DTYPE, FlowAdapter, _contract_error, load_test_recipe
from .minimax_h3_image_io import PROJECTIONS, TEXT_WIDTH

BLOCKS = "blocks"
PRESET_ID = "01M732Q89GSPYP058BTVGJDR89"
PRESET_NAME = "MiniMax-H3-Image"
LEVELS = (1.0, 0.9675236940383911, 0.8875485062599182, 0.75, 0.5327739119529724, 0.23200887441635132, 0.0)
STEPS = len(LEVELS) - 1
ADAPTER_FILE = "minimax_h3_image_training_adapter_v1.safetensors"
ADAPTER_SHA256 = "45a5d60d7dfb008461d9546a6849d8d41bd00fe45849bf2d525a9db5ed68bb60"
OWN_SETTINGS = {"rank": 16, "alpha": 16.0, "learning_rate": 1e-4, "caption_dropout": 0.0}


def step_of(sigma):
    return min(range(STEPS), key=lambda step: abs(LEVELS[step] - sigma))


@register
class MiniMaxH3ImageAdapter(FlowAdapter):
    family = "minimax_h3_image"
    label = "MiniMax-H3-Image"
    architecture = "minimax-h3-image"
    block_lists = (BLOCKS,)
    settings = "config"
    adapter_version = "1"
    validated_core_versions = VALIDATED_CORE_VERSIONS[family]
    footprint = Footprint(
        latent_channels=24, latent_factor=16, latent_bytes=4, text_width=TEXT_WIDTH, text_bytes=4, template_tokens=0,
    )
    noise = {
        "sampler": NOISE_SAMPLER, "logit_mean": 0.0, "logit_std": 1.0, "cutoff": 1.0, "uniform_ratio": 1.0,
        "grid_steps": STEPS, "shift": 1.0,
    }
    sample_profiles = {"faithful": {"steps": STEPS, "cfg": 1.0, "shift": 1.0}}
    bucket_step = 64
    resolutions = (512, 768, 1024)
    caption_style = "prose"
    precision = BF16
    formats = (INT8_CONVROT, BF16)
    memory_presets = ()
    ram_gb_min = 48
    base_note = "It has no base file: the training runs on the distilled file, with a training LoRA that is not part of the result."
    load_test = load_test_recipe(PRESET_ID, PRESET_NAME, steps=None, resolution="2048x2048")
    preset_fields = {"text_encoder": "text_encoder", "vae": "vae"}
    recipe_settings = {recipe: OWN_SETTINGS for recipe in ("character", "style", "object")}
    training_lora = {"file": ADAPTER_FILE, "sha256": ADAPTER_SHA256, "strength": 1.0}

    @property
    def io(self):
        from . import minimax_h3_image_io

        return minimax_h3_image_io

    def projections(self, blocks, index, has):
        for name in PROJECTIONS:
            part, projection = name.split(".")
            yield f"{blocks}.{index}.{part}", projection

    def check_contract(self, module):
        super().check_contract(module)
        found = tuple(getattr(module.config, "pdd_sigmas", ()))
        if found != LEVELS:
            raise _contract_error("does not have the six noise levels of MiniMax-H3-Image", {"attribute": "config.pdd_sigmas", "found": list(found)})

    def text_blocks(self, encoder):
        return encoder.module.model.layers

    def sample_sigmas(self, count, generator, noise):
        return torch.tensor(LEVELS)[torch.randint(STEPS, (count,), generator=generator)]

    def schedule(self, steps, shift, shape):
        return torch.tensor(LEVELS, dtype=TRAJECTORY_DTYPE)

    def forward(self, module, x, sigma, cond):
        lengths = cond.mask.sum(dim=1).tolist()
        return torch.cat([
            self._one(module, x[row:row + 1], step_of(sigma[row].item()), cond.context[row:row + 1, :length])
            for row, length in enumerate(lengths)
        ])

    def _one(self, module, x, step, context):
        level, following = (torch.tensor([LEVELS[place]], device=x.device) for place in (step, step + 1))
        return module(x[:, :, None], level, context, flow_map_target=following)[:, :, 0]
