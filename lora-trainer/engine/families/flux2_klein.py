import torch
from torch import nn

from .. import ENGINE_VERSION
from ..config import BF16, NOISE_SAMPLER
from ..core_versions import VALIDATED_CORE_VERSIONS
from ..errors import EngineError
from ..lora import KIND_LINEAR, Target
from ..noise import draw, time_shift
from . import Conditioning, FamilyAdapter, Footprint, Layout, LoadTestRecipe, register

ARCHITECTURE = "flux-2-klein-4b"
STEM_PREFIX = "lora_unet"
DOUBLE = "double_blocks"
SINGLE = "single_blocks"
STREAMS = ("img", "txt")
UNGUIDED_EPSILON = 1e-6
TRAJECTORY_DTYPE = torch.float32
NOISE_FIELDS = ("sampler", "logit_mean", "logit_std", "cutoff", "uniform_ratio", "grid_steps", "shift")
PRESET_ID = "01KX46YCC5RB5EGYY38SBMVKR5"
PRESET_NAME = "Flux2"
LOAD_TEST_MODE = "txt2img"
LOAD_TEST_STEPS = 4
LOAD_TEST_RESOLUTION = "512x512"
LOAD_TEST_STRENGTH = 1.0
MODEL_REF = "model:{}"
SAMPLE_SHIFT = 2.02


def _contract_error(message, detail):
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


def _stem(path):
    return f"{STEM_PREFIX}_{path.replace('.', '_')}"


def double_paths(index):
    for stream in STREAMS:
        yield f"{DOUBLE}.{index}.{stream}_attn", "qkv"
        yield f"{DOUBLE}.{index}.{stream}_attn", "proj"
        yield f"{DOUBLE}.{index}.{stream}_mlp", "0"
        yield f"{DOUBLE}.{index}.{stream}_mlp", "2"


def single_paths(index):
    yield f"{SINGLE}.{index}", "linear1"
    yield f"{SINGLE}.{index}", "linear2"


def _paths(doubles, singles):
    for index in range(doubles):
        yield from double_paths(index)
    for index in range(singles):
        yield from single_paths(index)


def _count(widths, prefix):
    return len({key.split(".")[1] for key in widths if key.startswith(prefix + ".")})


def load_test_form(denoiser, text_encoder, vae, lora):
    return {
        "steps": LOAD_TEST_STEPS,
        "resolution": LOAD_TEST_RESOLUTION,
        "diffusion_model": MODEL_REF.format(denoiser),
        "text_encoder": MODEL_REF.format(text_encoder),
        "vae": MODEL_REF.format(vae),
        "loras": [{"model": MODEL_REF.format(lora), "strength": LOAD_TEST_STRENGTH}],
    }


@register
class Flux2KleinAdapter(FamilyAdapter):
    family = "flux2_klein"
    label = "FLUX.2 Klein 4B"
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
        "faithful": {"steps": 50, "cfg": 4.0, "shift": SAMPLE_SHIFT},
        "fast": {"steps": 25, "cfg": 4.0, "shift": SAMPLE_SHIFT},
    }
    bucket_step = 64
    resolutions = (512, 768, 1024)
    caption_style = "prose"
    precision = BF16
    formats = (BF16,)
    memory_presets = ()
    load_test = LoadTestRecipe(PRESET_ID, PRESET_NAME, LOAD_TEST_MODE, load_test_form)
    preset_fields = {"text_encoder": "text_encoder", "vae": "vae"}

    def accepts(self, path):
        from . import flux2_klein_io

        return flux2_klein_io.accepts(path)

    def layout(self, path):
        from . import flux2_klein_io

        denoiser_format, widths = flux2_klein_io.layout(path)
        doubles, singles = _count(widths, DOUBLE), _count(widths, SINGLE)
        return Layout(denoiser_format, tuple(
            Target(None, name, KIND_LINEAR, *widths[f"{parent}.{name}"], (_stem(f"{parent}.{name}"),))
            for parent, name in _paths(doubles, singles)
        ))

    def load_text_encoder(self, path):
        from . import flux2_klein_io

        return flux2_klein_io.load_text_encoder(path)

    def encode_captions(self, encoder, texts):
        from . import flux2_klein_io

        return Conditioning(*flux2_klein_io.encode_captions(encoder, texts))

    def load_vae(self, path):
        from . import flux2_klein_io

        return flux2_klein_io.load_vae(path)

    def encode_images(self, vae, pixels):
        from . import moss_image_io

        return moss_image_io.encode_images(vae, pixels)

    def decode(self, vae, latents):
        from . import moss_image_io

        return moss_image_io.decode(vae, latents)

    def load_denoiser(self, path):
        from . import flux2_klein_io

        return flux2_klein_io.load_denoiser(path)

    def widen(self, vae):
        from . import moss_image_io

        return moss_image_io.widen(vae)

    def move(self, component, device):
        from . import moss_image_io

        return moss_image_io.move(component, device)

    def latent_shape(self, module, batch, height, width):
        from . import moss_image_io

        return moss_image_io.latent_shape(module.params.in_channels, batch, height, width)

    def check_contract(self, module):
        for name in (DOUBLE, SINGLE):
            blocks = getattr(module, name, None)
            if not isinstance(blocks, nn.ModuleList) or not len(blocks):
                raise _contract_error(f"has no non-empty block list {name!r}", {"attribute": name})
        if not hasattr(getattr(module, "params", None), "in_channels"):
            raise _contract_error("has no setting 'params.in_channels'", {"attribute": "params.in_channels"})
        for parent, name in _paths(len(module.double_blocks), len(module.single_blocks)):
            if not isinstance(getattr(module.get_submodule(parent), name, None), nn.Module):
                raise _contract_error(f"has no projection {parent}.{name}", {"attribute": f"{parent}.{name}"})

    def blocks(self, module):
        self.check_contract(module)
        return BlockChain(module.double_blocks, module.single_blocks)

    def lora_targets(self, module):
        self.check_contract(module)
        targets = []
        for parent, name in _paths(len(module.double_blocks), len(module.single_blocks)):
            owner = module.get_submodule(parent)
            linear = getattr(owner, name)
            targets.append(Target(owner, name, KIND_LINEAR, linear.in_features, linear.out_features, (_stem(f"{parent}.{name}"),)))
        return targets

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
        parameter = next(module.parameters())
        device = parameter.device
        dtype = getattr(module, "compute_dtype", None) or parameter.dtype
        guided = uncond is not None and abs(cfg - 1.0) >= UNGUIDED_EPSILON

        def velocity(x, sigma, conditioning):
            output = module(x.to(dtype), sigma.to(dtype), conditioning.context.to(device, dtype), attention_mask=conditioning.mask.to(device))
            return output.to(TRAJECTORY_DTYPE)

        with torch.no_grad():
            noise = torch.randn(shape, generator=torch.Generator().manual_seed(seed)).to(device, dtype)
            sigmas = time_shift(torch.linspace(1.0, 0.0, steps + 1, dtype=TRAJECTORY_DTYPE), shift).to(device)
            x = (sigmas[0] * noise).to(TRAJECTORY_DTYPE)
            ones = x.new_ones(shape[0])
            for sigma, sigma_next in zip(sigmas[:-1], sigmas[1:]):
                step = sigma * ones
                v = velocity(x, step, cond)
                if guided:
                    unconditional = velocity(x, step, uncond)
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
