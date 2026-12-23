import inspect

import torch
from torch import nn

from .. import ENGINE_VERSION
from ..config import ALL_BLOCKS, BF16, INT8_CONVROT, NOISE_SAMPLER
from ..core_versions import VALIDATED_CORE_VERSIONS
from ..errors import EngineError
from ..lora import KIND_FUSED_QKV, KIND_LINEAR, Target
from ..noise import draw
from . import Conditioning, FamilyAdapter, Footprint, Layout, LoadTestRecipe, register, running_device

ARCHITECTURE = "moss-image-base"
STEM_PREFIX = "lora_unet_layers"
QKV = "qkv"
QKV_PARTS = ("q", "k", "v")
PROJECTIONS = (QKV, "o", "ffn_up_gate", "ffn_down")
CONFIG_FIELDS = ("dim", "ffn_dim", "in_channels")
FORWARD_ARGUMENTS = ("attention_mask", "skip_layers")
TRAINING_TIMESTEPS = 1000
TRAINING_SHIFT = 1.0
UNCOND_SKIP_LAYERS = (22,)
UNGUIDED_EPSILON = 1e-6
TRAJECTORY_DTYPE = torch.float32
NOISE_FIELDS = ("sampler", "logit_mean", "logit_std", "cutoff", "uniform_ratio", "grid_steps")
PRESET_ID = "01M52YQH5XRAH60J82RY5NTM2V"
PRESET_NAME = "MOSS-Image"
LOAD_TEST_MODE = "txt2img"
LOAD_TEST_SPEED_PROFILE = "custom"
LOAD_TEST_STEPS = 8
LOAD_TEST_RESOLUTION = "512x512"
LOAD_TEST_STRENGTH = 1.0
MODEL_REF = "model:{}"


def _contract_error(message, detail):
    return EngineError("core_contract", f"the denoiser of the core {message}", detail)


def _grid(count, shift, total):
    lower = shift / (total + shift - 1.0)
    values = torch.linspace(1.0, lower, count, dtype=torch.float32)
    return shift * values / (1.0 + (shift - 1.0) * values)


def moss_grid_sigmas(steps, shift):
    sigmas = _grid(steps, shift, TRAINING_TIMESTEPS)
    training = _grid(TRAINING_TIMESTEPS, TRAINING_SHIFT, TRAINING_TIMESTEPS).flip(0)
    upper = torch.searchsorted(training, sigmas).clamp(max=TRAINING_TIMESTEPS - 1)
    lower = (upper - 1).clamp(min=0)
    closer_below = (sigmas - training[lower]).abs() <= (training[upper] - sigmas).abs()
    snapped = torch.unique_consecutive(training[torch.where(closer_below, lower, upper)])
    return torch.cat((snapped, snapped.new_zeros(1)))


def _stem(index, name):
    return f"{STEM_PREFIX}_{index}_proj_{name}"


def _block_targets(index, parent, widths):
    stems = tuple(_stem(index, part) for part in QKV_PARTS)
    targets = [Target(parent, QKV, KIND_FUSED_QKV, *widths[QKV], stems)]
    for name in PROJECTIONS[1:]:
        targets.append(Target(parent, name, KIND_LINEAR, *widths[name], (_stem(index, name),)))
    return targets


def load_test_form(denoiser, text_encoder, vae, lora):
    return {
        "speed_profile": LOAD_TEST_SPEED_PROFILE,
        "steps": LOAD_TEST_STEPS,
        "resolution": LOAD_TEST_RESOLUTION,
        "diffusion_model": MODEL_REF.format(denoiser),
        "text_encoder": MODEL_REF.format(text_encoder),
        "vae": MODEL_REF.format(vae),
        "loras": [{"model": MODEL_REF.format(lora), "strength": LOAD_TEST_STRENGTH}],
    }


@register
class MossImageAdapter(FamilyAdapter):
    family = "moss_image"
    label = "MOSS-Image"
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
    bucket_step = 64
    resolutions = (512, 768, 1024)
    caption_style = "prose"
    precision = BF16
    stored_blocks = ("layers",)
    formats = (INT8_CONVROT, BF16)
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
    load_test = LoadTestRecipe(PRESET_ID, PRESET_NAME, LOAD_TEST_MODE, load_test_form)
    preset_fields = {"text_encoder": "text_encoder", "vae": "vae"}

    def accepts(self, path):
        from . import moss_image_io

        return moss_image_io.accepts(path)

    def layout(self, path):
        from . import moss_image_io

        denoiser_format, widths = moss_image_io.layout(path)
        return Layout(denoiser_format, tuple(
            target for index, block in enumerate(widths) for target in _block_targets(index, None, block)
        ))

    def load_text_encoder(self, path):
        from . import moss_image_io

        return moss_image_io.load_text_encoder(path)

    def encode_captions(self, encoder, texts):
        from . import moss_image_io

        return Conditioning(*moss_image_io.encode_captions(encoder, texts))

    def load_vae(self, path):
        from . import moss_image_io

        return moss_image_io.load_vae(path)

    def encode_images(self, vae, pixels):
        from . import moss_image_io

        return moss_image_io.encode_images(vae, pixels)

    def decode(self, vae, latents):
        from . import moss_image_io

        return moss_image_io.decode(vae, latents)

    def load_denoiser(self, path):
        from . import moss_image_io

        return moss_image_io.load_denoiser(path)

    def widen(self, vae):
        from . import moss_image_io

        return moss_image_io.widen(vae)

    def move(self, component, device):
        from . import moss_image_io

        return moss_image_io.move(component, device)

    def latent_shape(self, module, batch, height, width):
        from . import moss_image_io

        return moss_image_io.latent_shape(module.cfg.in_channels, batch, height, width)

    def check_contract(self, module):
        layers = getattr(module, "layers", None)
        if not isinstance(layers, nn.ModuleList) or not len(layers):
            raise _contract_error("has no non-empty block list 'layers'", {"attribute": "layers"})
        settings = getattr(module, "cfg", None)
        for name in CONFIG_FIELDS:
            if not hasattr(settings, name):
                raise _contract_error(f"has no setting 'cfg.{name}'", {"attribute": f"cfg.{name}"})
        accepted = inspect.signature(module.forward).parameters
        for name in FORWARD_ARGUMENTS:
            if name not in accepted:
                raise _contract_error(f"takes no argument {name!r} in its forward", {"attribute": f"forward.{name}"})
        for index, block in enumerate(layers):
            projections = getattr(block, "proj", None)
            if not isinstance(projections, nn.ModuleDict):
                raise _contract_error(f"has no projection table 'proj' in block {index}", {"block": index, "attribute": "proj"})
            for name in PROJECTIONS:
                if name not in projections:
                    raise _contract_error(
                        f"has no projection {name!r} in block {index}", {"block": index, "attribute": f"proj.{name}"}
                    )

    def blocks(self, module):
        self.check_contract(module)
        return module.layers

    def lora_targets(self, module):
        dim, ffn = module.cfg.dim, module.cfg.ffn_dim
        widths = {QKV: (dim, len(QKV_PARTS) * dim), "o": (dim, dim), "ffn_up_gate": (dim, 2 * ffn), "ffn_down": (ffn, dim)}
        return [target for index, block in enumerate(self.blocks(module)) for target in _block_targets(index, block.proj, widths)]

    def sample_sigmas(self, count, generator, noise):
        return draw(count, generator, noise)

    def noisy_input(self, latents, noise, sigma):
        sigma = sigma.reshape(-1, *[1] * (latents.ndim - 1))
        return (1 - sigma) * latents + sigma * noise

    def target(self, latents, noise):
        return noise - latents

    def forward(self, module, x, sigma, cond):
        return module(x, sigma, cond.context, attention_mask=cond.mask)

    def sample(self, module, cond, uncond, shape, steps, cfg, shift, seed):
        device = running_device(module)
        dtype = getattr(module, "compute_dtype", None) or next(module.parameters()).dtype
        skip = frozenset(index for index in UNCOND_SKIP_LAYERS if index < len(module.layers))
        guided = uncond is not None and abs(cfg - 1.0) >= UNGUIDED_EPSILON

        def velocity(x, sigma, conditioning, skip_layers=None):
            output = module(
                x.to(dtype), sigma.to(dtype), conditioning.context.to(device, dtype),
                attention_mask=conditioning.mask.to(device), skip_layers=skip_layers,
            )
            return output.to(TRAJECTORY_DTYPE)

        with torch.no_grad():
            noise = torch.randn(shape, generator=torch.Generator().manual_seed(seed)).to(device, dtype)
            sigmas = moss_grid_sigmas(steps, shift).to(device)
            x = (sigmas[0] * noise).to(TRAJECTORY_DTYPE)
            ones = x.new_ones(shape[0])
            for sigma, sigma_next in zip(sigmas[:-1], sigmas[1:]):
                step = sigma * ones
                v = velocity(x, step, cond)
                if guided:
                    unconditional = velocity(x, step, uncond, skip or None)
                    v = unconditional + cfg * (v - unconditional)
                x = x + (sigma_next - sigma) * v
            return x.to(dtype)

    def export_metadata(self, config):
        metadata = {
            "modelspec.architecture": ARCHITECTURE,
            "modelspec.trigger_phrase": config.dataset.trigger,
            "lora.rank": str(config.lora.rank),
            "lora.alpha": str(config.lora.alpha),
        }
        metadata.update({f"noise.{name}": str(getattr(config.noise, name)) for name in NOISE_FIELDS})
        metadata.update({
            "dataset.trigger": config.dataset.trigger,
            "base_model.id": config.weights.denoiser.model_id,
            "base_model.sha256": config.weights.denoiser.sha256,
            "engine.version": ENGINE_VERSION,
        })
        return metadata
