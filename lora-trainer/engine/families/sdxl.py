from functools import partial

import torch

from ..config import BF16, NOISE_SAMPLER
from ..core_versions import VALIDATED_CORE_VERSIONS
from ..lora import KIND_LINEAR, KIND_LORA, Target
from . import Footprint, LoadTestRecipe, pack, register, running_device
from .flow import (
    LOAD_TEST_MODE, LOAD_TEST_SETTINGS, LOAD_TEST_STRENGTH, MODEL_REF, TRAJECTORY_DTYPE, UNGUIDED_EPSILON, FlowAdapter,
    forward_without_padding, stem,
)
from .sdxl_io import BLOCKS, CONTEXT_WIDTH, ENDS, FILE_FORMATS, POOLED_WIDTH, PROJECTIONS, STAGES, checkpoint_name

PRESET_ID = "01K0W24A3RADXXABH16YQ7KE90"
PRESET_NAME = "SDXL"
TIMESTEPS = 1000
BETA_START, BETA_END = 0.00085, 0.012
KARRAS_RHO = 7.0
LATENT_FACTOR = 8


def load_test_form(denoiser, text_encoder, vae, lora):
    return {
        **LOAD_TEST_SETTINGS,
        "model": MODEL_REF.format(denoiser),
        "loras": [{"model": MODEL_REF.format(lora), "strength": LOAD_TEST_STRENGTH}],
    }


def kept_signal():
    betas = torch.linspace(BETA_START**0.5, BETA_END**0.5, TIMESTEPS, dtype=torch.float64) ** 2
    return torch.cumprod(1 - betas, dim=0)


def noise_levels():
    kept = kept_signal()
    return ((1 - kept) / kept).sqrt()


def timesteps(sigma):
    as_the_model_gets_it = sigma.to(torch.bfloat16).to(TRAJECTORY_DTYPE)
    return (as_the_model_gets_it * TIMESTEPS).round().long().clamp(1, TIMESTEPS) - 1


def _predict(module, x, steps, context):
    height, width = (side * LATENT_FACTOR for side in x.shape[-2:])
    sizes = x.new_tensor([[height, width, 0, 0, height, width]], dtype=TRAJECTORY_DTYPE).expand(len(x), -1)
    pooled, states = context[:, 0, :POOLED_WIDTH], context[:, 1:]
    return module(
        x, steps, encoder_hidden_states=states, added_cond_kwargs={"text_embeds": pooled, "time_ids": sizes}, return_dict=False,
    )[0]


@register
class SdxlAdapter(FlowAdapter):
    family = "sdxl"
    label = "SDXL"
    architecture = "stable-diffusion-xl-v1-base"
    settings = "config"
    block_lists = tuple(f"{place}.{BLOCKS}" for _stage, place, _depth in STAGES)
    stored_blocks = tuple(f"{stage}.{BLOCKS}" for stage, _place, _depth in STAGES)
    adapter_version = "1"
    validated_core_versions = VALIDATED_CORE_VERSIONS[family]
    footprint = Footprint(
        latent_channels=4, latent_factor=LATENT_FACTOR, latent_bytes=4, text_width=CONTEXT_WIDTH, text_bytes=4, template_tokens=78,
    )
    noise = {
        "sampler": NOISE_SAMPLER, "logit_mean": 0.0, "logit_std": 1.0, "cutoff": 1.0, "uniform_ratio": 1.0,
        "grid_steps": TIMESTEPS, "shift": 1.0,
    }
    sample_profiles = {
        "faithful": {"steps": 30, "cfg": 5.0, "shift": 1.0},
        "fast": {"steps": 15, "cfg": 5.0, "shift": 1.0},
    }
    bucket_step = 64
    resolutions = (512, 768, 1024)
    caption_style = "prose"
    precision = BF16
    formats = tuple(FILE_FORMATS.values())
    lora_kinds = (KIND_LORA,)
    single_file = True
    memory_presets = ()
    load_test = LoadTestRecipe(PRESET_ID, PRESET_NAME, LOAD_TEST_MODE, load_test_form)

    @property
    def io(self):
        from . import sdxl_io

        return sdxl_io

    def weight_bytes(self, path):
        return self.io.denoiser_bytes(path)

    def projections(self, blocks, index, has):
        if index == 0:
            for name in ENDS:
                yield blocks.removesuffix(f".{BLOCKS}"), name
        for parent, name in PROJECTIONS:
            yield f"{blocks}.{index}.{parent}", name

    def target_for(self, owner, parent, name, widths):
        return Target(owner, name, KIND_LINEAR, *widths, (stem(checkpoint_name(f"{parent}.{name}")),))

    def encode_captions(self, encoder, texts):
        return pack(self.io.encode_captions(encoder, texts))

    def widen(self, vae):
        return vae

    def noisy_input(self, latents, noise, sigma):
        kept = kept_signal()[timesteps(sigma)].to(latents.dtype).reshape(-1, *[1] * (latents.ndim - 1))
        return kept.sqrt() * latents + (1 - kept).sqrt() * noise

    def target(self, latents, noise):
        return noise

    def forward(self, module, x, sigma, cond):
        return forward_without_padding(partial(_predict, module), x, timesteps(sigma), cond)

    def schedule(self, steps, shift, shape):
        levels = noise_levels().to(TRAJECTORY_DTYPE)
        low, high = (level.item() ** (1 / KARRAS_RHO) for level in (levels[0], levels[-1]))
        return torch.cat([(high + torch.linspace(0, 1, steps) * (low - high)) ** KARRAS_RHO, torch.zeros(1)])

    def sample(self, module, cond, uncond, shape, steps, cfg, shift, seed):
        device, dtype = running_device(module), next(module.parameters()).dtype
        guided = uncond is not None and abs(cfg - 1.0) >= UNGUIDED_EPSILON
        levels = noise_levels().log().to(TRAJECTORY_DTYPE)

        def predicted(x, step, conditioning):
            found = forward_without_padding(partial(_predict, module), x.to(dtype), step, conditioning.to(device, dtype))
            return found.to(TRAJECTORY_DTYPE)

        def denoised(x, sigma):
            step = (sigma.log() - levels).abs().argmin().expand(shape[0]).to(device)
            scaled = x / (sigma.item() ** 2 + 1) ** 0.5
            noise = predicted(scaled, step, cond)
            if guided:
                unconditional = predicted(scaled, step, uncond)
                noise = unconditional + cfg * (noise - unconditional)
            return x - sigma.item() * noise

        with torch.no_grad():
            sigmas = self.schedule(steps, shift, shape)
            x = torch.randn(shape, generator=torch.Generator().manual_seed(seed)).to(device) * sigmas[0].item()
            before = None
            for index, (sigma, following) in enumerate(zip(sigmas[:-1], sigmas[1:])):
                clean = denoised(x, sigma)
                if following == 0:
                    x = clean
                    break
                step = (sigma / following).log()
                direction = clean
                if before is not None:
                    ratio = ((sigmas[index - 1] / sigma).log() / step).item()
                    direction = clean + (clean - before) / (2 * ratio)
                x = (following / sigma).item() * x - torch.expm1(-step).item() * direction
                before = clean
            return x.to(dtype)
