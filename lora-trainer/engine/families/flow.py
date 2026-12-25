from types import ModuleType

import torch
from torch import nn

from .. import ENGINE_VERSION
from ..config import ALL_BLOCKS, BF16, COMPILE_BLOCKS, COMPUTE_MODEL, INT8_CONVROT, NOISE_SAMPLER
from ..errors import EngineError
from ..lora import KIND_FUSED_QKV, KIND_LINEAR, Target
from ..noise import draw, time_shift
from . import Conditioning, FamilyAdapter, Layout, LoadTestRecipe, running_device

STEM_PREFIX = "lora_unet"
UNGUIDED_EPSILON = 1e-6
TRAJECTORY_DTYPE = torch.float32
LOAD_TEST_MODE = "txt2img"
LOAD_TEST_SETTINGS = {"steps": 4, "resolution": "512x512"}
LOAD_TEST_STRENGTH = 1.0
MODEL_REF = "model:{}"
SHORT_RUNS = {"date": "2026-12-24", "card_gb": 12}
SAMPLE_SIDE = 1024
LOGIT_NORMAL = {
    "sampler": NOISE_SAMPLER, "logit_mean": 0.0, "logit_std": 1.0, "cutoff": 1.0, "uniform_ratio": 0.0, "grid_steps": 1000, "shift": 1.0,
}


def contract_error(message, detail):
    return EngineError("core_contract", f"the denoiser of the core {message}", detail)


class BlockChain:
    def __init__(self, *lists):
        self.lists = lists

    def _place(self, index):
        for blocks in self.lists:
            if index < len(blocks):
                return blocks, index
            index -= len(blocks)
        raise IndexError(index)

    def __len__(self):
        return sum(len(blocks) for blocks in self.lists)

    def __iter__(self):
        for blocks in self.lists:
            yield from blocks

    def __getitem__(self, index):
        blocks, place = self._place(index)
        return blocks[place]

    def __setitem__(self, index, block):
        blocks, place = self._place(index)
        blocks[place] = block


def load_test_recipe(preset_id, preset_name, denoiser_sha256=None, denoiser_file=None, **settings):
    def form(denoiser, text_encoder, vae, lora):
        return {
            **{name: value for name, value in {**LOAD_TEST_SETTINGS, **settings}.items() if value is not None},
            "diffusion_model": MODEL_REF.format(denoiser),
            "text_encoder": MODEL_REF.format(text_encoder),
            "vae": MODEL_REF.format(vae),
            "loras": [{"model": MODEL_REF.format(lora), "strength": LOAD_TEST_STRENGTH}],
        }

    return LoadTestRecipe(preset_id, preset_name, LOAD_TEST_MODE, form, denoiser_sha256, denoiser_file)


def short_run_preset(name, stored, **measures):
    return {
        "id": name, "format": stored, "vram_gb": [11.5, 16], "ram_gb_min": 24, "gradient_checkpointing": ALL_BLOCKS, "offloaded_blocks": 0,
        "text_encoder_on_cpu": True, "decode_on_cpu": True, "compile": COMPILE_BLOCKS, "lora_compute": COMPUTE_MODEL,
        "measured": {**SHORT_RUNS, "pixels": SAMPLE_SIDE**2, **measures},
    }


def short_run_profiles(cfg, shift, **timed):
    return {
        name: {"steps": steps, "cfg": cfg, "shift": shift, "measured": {**SHORT_RUNS, "side": SAMPLE_SIDE, "seconds_per_image": seconds}}
        for name, (steps, seconds) in timed.items()
    }


def stem(path):
    return f"{STEM_PREFIX}_{path.replace('.', '_')}"


def fused_target(owner, parent, name, widths, parts):
    return Target(owner, name, KIND_FUSED_QKV, *widths, tuple(stem(f"{parent}.{part}") for part in parts))


def _count(widths, prefix):
    return len({key[len(prefix) + 1:].split(".")[0] for key in widths if key.startswith(prefix + ".")})


def _submodule(module, path):
    try:
        return module.get_submodule(path)
    except AttributeError:
        return None


def forward_with_mask(module, x, sigma, cond, **options):
    return module(x, sigma, cond.context, attention_mask=cond.mask, **options)


def forward_without_padding(module, x, sigma, cond):
    lengths = cond.mask.sum(dim=1).tolist()
    if len(set(lengths)) == 1:
        return module(x, sigma, cond.context[:, :lengths[0]])
    return torch.cat([
        module(x[row:row + 1], sigma[row:row + 1], cond.context[row:row + 1, :length]) for row, length in enumerate(lengths)
    ])


class FlowAdapter(FamilyAdapter):
    io: ModuleType
    architecture: str
    settings = "params"
    channels = "in_channels"
    bucket_step = 64
    resolutions = (512, 768, 1024)
    caption_style = "prose"
    precision = BF16
    formats = (INT8_CONVROT, BF16)
    memory_presets = ()
    preset_fields = {"text_encoder": "text_encoder", "vae": "vae"}

    @property
    def block_lists(self):
        return tuple(self.io.DENOISER.blocks)

    @property
    def stored_blocks(self):
        return self.block_lists

    def paths(self, blocks, index, has):
        return [f"{blocks}.{index}.{projection}" for projection in self.io.DENOISER.blocks[blocks].projections]

    def target_for(self, owner, parent, name, widths):
        return Target(owner, name, KIND_LINEAR, *widths, (stem(f"{parent}.{name}"),))

    def _every_path(self, count, has):
        for blocks in self.block_lists:
            for index in range(count(blocks)):
                for path in self.paths(blocks, index, has):
                    parent, _, name = path.rpartition(".")
                    yield parent, name

    def accepts(self, path):
        return self.io.accepts(path)

    def layout(self, path):
        denoiser_format, widths = self.io.layout(path)
        return Layout(denoiser_format, tuple(
            self.target_for(None, parent, name, widths[f"{parent}.{name}"])
            for parent, name in self._every_path(lambda blocks: _count(widths, blocks), lambda path: path in widths)
        ))

    def load_text_encoder(self, path):
        return self.io.load_text_encoder(path)

    def encode_captions(self, encoder, texts):
        return Conditioning(*self.io.encode_captions(encoder, texts))

    def load_vae(self, path):
        return self.io.load_vae(path)

    def encode_images(self, vae, pixels):
        return self.io.encode_images(vae, pixels)

    def decode(self, vae, latents):
        return self.io.decode(vae, latents)

    def load_denoiser(self, path):
        return self.io.load_denoiser(path)

    def widen(self, vae):
        return self.io.widen(vae)

    def move(self, component, device):
        return self.io.move(component, device)

    def latent_shape(self, module, batch, height, width):
        factor = self.footprint.latent_factor
        return (batch, getattr(getattr(module, self.settings), self.channels), height // factor, width // factor)

    def _module_paths(self, module):
        return self._every_path(
            lambda blocks: len(module.get_submodule(blocks)), lambda path: _submodule(module, path) is not None,
        )

    def check_contract(self, module):
        for name in self.block_lists:
            blocks = _submodule(module, name)
            if not isinstance(blocks, nn.ModuleList) or not len(blocks):
                raise contract_error(f"has no non-empty block list {name!r}", {"attribute": name})
        if not hasattr(getattr(module, self.settings, None), self.channels):
            attribute = f"{self.settings}.{self.channels}"
            raise contract_error(f"has no setting {attribute!r}", {"attribute": attribute})
        for parent, name in self._module_paths(module):
            if not isinstance(getattr(module.get_submodule(parent), name, None), nn.Module):
                raise contract_error(f"has no projection {parent}.{name}", {"attribute": f"{parent}.{name}"})

    def blocks(self, module):
        self.check_contract(module)
        return BlockChain(*(module.get_submodule(name) for name in self.block_lists))

    def lora_targets(self, module):
        self.check_contract(module)
        targets = []
        for parent, name in self._module_paths(module):
            owner = module.get_submodule(parent)
            linear = getattr(owner, name)
            targets.append(self.target_for(owner, parent, name, (linear.in_features, linear.out_features)))
        return targets

    def sample_sigmas(self, count, generator, noise):
        return draw(count, generator, noise)

    def noisy_input(self, latents, noise, sigma):
        sigma = sigma.reshape(-1, *[1] * (latents.ndim - 1))
        return (1 - sigma) * latents + sigma * noise

    def target(self, latents, noise):
        return noise - latents

    def schedule(self, steps, shift, shape):
        return time_shift(torch.linspace(1.0, 0.0, steps + 1, dtype=TRAJECTORY_DTYPE), shift)

    def forward(self, module, x, sigma, cond):
        return forward_without_padding(module, x, sigma, cond)

    def forward_unconditional(self, module, x, sigma, cond):
        return self.forward(module, x, sigma, cond)

    def sample(self, module, cond, uncond, shape, steps, cfg, shift, seed):
        device = running_device(module)
        dtype = getattr(module, "compute_dtype", None) or next(module.parameters()).dtype
        guided = uncond is not None and abs(cfg - 1.0) >= UNGUIDED_EPSILON

        def velocity(forward, x, sigma, conditioning):
            return forward(module, x.to(dtype), sigma.to(dtype), conditioning.to(device, dtype)).to(TRAJECTORY_DTYPE)

        with torch.no_grad():
            noise = torch.randn(shape, generator=torch.Generator().manual_seed(seed)).to(device, dtype)
            sigmas = self.schedule(steps, shift, shape).to(device)
            x = (sigmas[0] * noise).to(TRAJECTORY_DTYPE)
            ones = x.new_ones(shape[0])
            for sigma, sigma_next in zip(sigmas[:-1], sigmas[1:]):
                step = sigma * ones
                v = velocity(self.forward, x, step, cond)
                if guided:
                    unconditional = velocity(self.forward_unconditional, x, step, uncond)
                    v = unconditional + cfg * (v - unconditional)
                x = x + (sigma_next - sigma) * v
            return x.to(dtype)

    def export_metadata(self, config):
        metadata = {
            "modelspec.architecture": self.architecture,
            "modelspec.trigger_phrase": config.dataset.trigger,
            "lora.rank": str(config.lora.rank),
            "lora.alpha": str(config.lora.alpha),
        }
        metadata.update({f"noise.{name}": str(getattr(config.noise, name)) for name in self.noise})
        metadata.update({
            "dataset.trigger": config.dataset.trigger,
            "base_model.id": config.weights.denoiser.model_id,
            "base_model.sha256": config.weights.denoiser.sha256,
            "engine.version": ENGINE_VERSION,
        })
        return metadata
