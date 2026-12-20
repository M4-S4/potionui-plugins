import importlib
from collections.abc import Callable
from dataclasses import dataclass

from torch import Tensor

from ..errors import EngineError

FAMILIES = ("moss_image",)
REQUIRED_ATTRIBUTES = (
    "family", "adapter_version", "validated_core_versions", "footprint", "noise", "sample_profiles", "bucket_step",
    "resolutions", "precision", "memory_presets", "load_test",
)
REQUIRED_METHODS = (
    "accepts", "load_text_encoder", "encode_captions", "load_vae", "encode_images", "decode", "load_denoiser",
    "check_contract", "blocks", "lora_targets", "sample_sigmas", "noisy_input", "target", "forward", "sample",
    "export_metadata", "move", "latent_shape", "layout",
)

_ADAPTERS = {}
_INSTANCES = {}


@dataclass(frozen=True)
class Conditioning:
    context: Tensor
    mask: Tensor


@dataclass(frozen=True)
class Footprint:
    latent_channels: int
    latent_factor: int
    latent_bytes: int
    text_width: int
    text_bytes: int
    template_tokens: int


@dataclass(frozen=True)
class Layout:
    format: str
    targets: tuple


@dataclass(frozen=True)
class LoadTestRecipe:
    preset_id: str
    preset_name: str
    mode: str
    form_data: Callable


class FamilyAdapter:
    family: str
    adapter_version: str
    validated_core_versions: tuple
    footprint: Footprint
    noise: dict
    sample_profiles: dict
    bucket_step: int
    resolutions: tuple
    precision: str
    memory_presets: tuple
    load_test: LoadTestRecipe
    preset_fields: dict = {}

    def accepts(self, path):
        raise NotImplementedError

    def layout(self, path):
        raise NotImplementedError

    def load_text_encoder(self, path):
        raise NotImplementedError

    def encode_captions(self, encoder, texts):
        raise NotImplementedError

    def load_vae(self, path):
        raise NotImplementedError

    def encode_images(self, vae, pixels):
        raise NotImplementedError

    def decode(self, vae, latents):
        raise NotImplementedError

    def load_denoiser(self, path):
        raise NotImplementedError

    def check_contract(self, module):
        raise NotImplementedError

    def blocks(self, module):
        raise NotImplementedError

    def lora_targets(self, module):
        raise NotImplementedError

    def sample_sigmas(self, count, generator, noise):
        raise NotImplementedError

    def noisy_input(self, latents, noise, sigma):
        raise NotImplementedError

    def target(self, latents, noise):
        raise NotImplementedError

    def forward(self, module, x, sigma, cond):
        raise NotImplementedError

    def sample(self, module, cond, uncond, shape, steps, cfg, shift, seed):
        raise NotImplementedError

    def export_metadata(self, config):
        raise NotImplementedError

    def move(self, component, device):
        raise NotImplementedError

    def latent_shape(self, module, batch, height, width):
        raise NotImplementedError


def register(adapter_class):
    for name in REQUIRED_ATTRIBUTES:
        if not hasattr(adapter_class, name):
            raise TypeError(f"adapter {adapter_class.__name__} does not define the attribute {name}")
    for name in REQUIRED_METHODS:
        if getattr(adapter_class, name, None) is getattr(FamilyAdapter, name):
            raise TypeError(f"adapter {adapter_class.__name__} does not define the method {name}")
    if not adapter_class.sample_profiles:
        raise TypeError(f"adapter {adapter_class.__name__} defines no profile in sample_profiles")
    _ADAPTERS[adapter_class.family] = adapter_class
    return adapter_class


def get(family):
    if family not in FAMILIES:
        raise EngineError(
            "config",
            f"unknown model family {family!r}, known families: {', '.join(FAMILIES)}",
            {"family": family, "known": list(FAMILIES)},
        )
    if family not in _INSTANCES:
        importlib.import_module(f"{__name__}.{family}")
        _INSTANCES[family] = _ADAPTERS[family]()
    return _INSTANCES[family]
