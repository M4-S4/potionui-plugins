import inspect

import torch
from torch import nn

from ..config import ALL_BLOCKS, INT8_CONVROT, NOISE_SAMPLER
from ..core_versions import VALIDATED_CORE_VERSIONS
from . import Footprint, moss_image_io, register
from .flow import TRAJECTORY_DTYPE, FlowAdapter, contract_error, forward_with_mask, fused_target, load_test_recipe
from .moss_image_io import FUSED_QKV, PROJECTIONS, SPLIT_QKV

CONFIG_FIELDS = ("dim", "ffn_dim", "in_channels")
FORWARD_ARGUMENTS = ("attention_mask", "skip_layers")
TRAINING_TIMESTEPS = 1000
TRAINING_SHIFT = 1.0
UNCOND_SKIP_LAYERS = (22,)
PRESET_ID = "01M52YQH5XRAH60J82RY5NTM2V"
PRESET_NAME = "MOSS-Image"


def _grid(count, shift, total):
    lower = shift / (total + shift - 1.0)
    values = torch.linspace(1.0, lower, count, dtype=TRAJECTORY_DTYPE)
    return shift * values / (1.0 + (shift - 1.0) * values)


def moss_grid_sigmas(steps, shift):
    sigmas = _grid(steps, shift, TRAINING_TIMESTEPS)
    training = _grid(TRAINING_TIMESTEPS, TRAINING_SHIFT, TRAINING_TIMESTEPS).flip(0)
    upper = torch.searchsorted(training, sigmas).clamp(max=TRAINING_TIMESTEPS - 1)
    lower = (upper - 1).clamp(min=0)
    closer_below = (sigmas - training[lower]).abs() <= (training[upper] - sigmas).abs()
    snapped = torch.unique_consecutive(training[torch.where(closer_below, lower, upper)])
    return torch.cat((snapped, snapped.new_zeros(1)))


@register
class MossImageAdapter(FlowAdapter):
    io = moss_image_io
    family = "moss_image"
    label = "MOSS-Image"
    architecture = "moss-image-base"
    settings = "cfg"
    adapter_version = "1"
    validated_core_versions = VALIDATED_CORE_VERSIONS[family]
    footprint = Footprint(
        latent_channels=128, latent_factor=16, latent_bytes=4, text_width=4096, text_bytes=4, template_tokens=10,
    )
    noise = {
        "sampler": NOISE_SAMPLER, "logit_mean": -1.09, "logit_std": 0.95, "cutoff": 0.95, "uniform_ratio": 0.01,
        "grid_steps": 1000,
    }
    sample_profiles = {
        "faithful": {
            "steps": 50, "cfg": 3.0, "shift": 5.0,
            "measured": {"seconds_per_image": 163.0, "date": "2026-12-20", "card_gb": 12, "side": 1024},
        },
        "fast": {"steps": 25, "cfg": 3.0, "shift": 5.0},
        "turbo": {
            "steps": 8, "cfg": 1.0, "shift": 5.0,
            "measured": {"seconds_per_image": 31.0, "date": "2026-12-20", "card_gb": 12, "side": 1024},
            "speed_lora": {
                "file": "HaDeS-MOSS-Turbo-8steps-v2.0.safetensors",
                "sha256": "915f15f9720849ec8bc63f314eec9cc822dd6009db7d67d1fe8abb91fac51a59", "strength": 1.0,
            },
        },
        "turbo_sft": {
            "steps": 4, "cfg": 1.0, "shift": 5.0,
            "speed_lora": {
                "file": "moss_image_sft_4_steps_lora_v2_600_avg_rank_72_bf16.safetensors",
                "sha256": "632ff58fba4b09893ba591c043f447240768cf9ac989e12bffa25f5d684b6616", "strength": 1.0,
            },
        },
    }
    memory_presets = (
        {
            "id": "moss-int8-12gb", "format": INT8_CONVROT, "vram_gb": [11.5, 16], "ram_gb_min": 24,
            "gradient_checkpointing": ALL_BLOCKS, "offloaded_blocks": 0, "text_encoder_on_cpu": True, "decode_on_cpu": True,
            "text_encoder_gpu_min_free_mib": 9200, "compile": "blocks", "lora_compute": "model",
            "measured": {
                "date": "2026-12-19", "card_gb": 12, "pixels": 1048576, "allocated_mib": 8209, "reserved_mib": 8760,
                "driver_peak_mib": 9854, "render_peak_mib": 9307, "idle_mib": 740, "steps_per_second": [0.387, 0.395],
                "preservation_slowdown": 2.28, "weights_mib": 5163,
            },
        },
    )
    recipe_settings = {recipe: {"preservation": 1.0} for recipe in ("style", "object", "creature", "clothing", "place", "pose")}
    settings_tried = True
    kept_block_mib = 950
    load_test = load_test_recipe(PRESET_ID, PRESET_NAME, speed_profile="custom", steps=8)

    def target_for(self, owner, parent, name, widths):
        if name == FUSED_QKV:
            return fused_target(owner, parent, name, widths, SPLIT_QKV)
        return super().target_for(owner, parent, name, widths)

    def check_contract(self, module):
        layers = getattr(module, "layers", None)
        if not isinstance(layers, nn.ModuleList) or not len(layers):
            raise contract_error("has no non-empty block list 'layers'", {"attribute": "layers"})
        settings = getattr(module, "cfg", None)
        for name in CONFIG_FIELDS:
            if not hasattr(settings, name):
                raise contract_error(f"has no setting 'cfg.{name}'", {"attribute": f"cfg.{name}"})
        accepted = inspect.signature(module.forward).parameters
        for name in FORWARD_ARGUMENTS:
            if name not in accepted:
                raise contract_error(f"takes no argument {name!r} in its forward", {"attribute": f"forward.{name}"})
        for index, block in enumerate(layers):
            projections = getattr(block, "proj", None)
            if not isinstance(projections, nn.ModuleDict):
                raise contract_error(f"has no projection table 'proj' in block {index}", {"block": index, "attribute": "proj"})
            for name in (FUSED_QKV, *PROJECTIONS):
                if name not in projections:
                    raise contract_error(
                        f"has no projection {name!r} in block {index}", {"block": index, "attribute": f"proj.{name}"}
                    )

    def blocks(self, module):
        self.check_contract(module)
        return module.layers

    def lora_targets(self, module):
        self.check_contract(module)
        dim, ffn = module.cfg.dim, module.cfg.ffn_dim
        widths = {FUSED_QKV: (dim, len(SPLIT_QKV) * dim), "o": (dim, dim), "ffn_up_gate": (dim, 2 * ffn), "ffn_down": (ffn, dim)}
        return [
            self.target_for(module.get_submodule(parent), parent, name, widths[name]) for parent, name in self._module_paths(module)
        ]

    def schedule(self, steps, shift, shape):
        return moss_grid_sigmas(steps, shift)

    def forward(self, module, x, sigma, cond):
        return forward_with_mask(module, x, sigma, cond)

    def forward_unconditional(self, module, x, sigma, cond):
        skipped = frozenset(index for index in UNCOND_SKIP_LAYERS if index < len(module.layers))
        return forward_with_mask(module, x, sigma, cond, skip_layers=skipped or None)
