import importlib
from collections.abc import Callable
from dataclasses import dataclass

import torch
from torch import Tensor
from torch.nn.utils.rnn import pad_sequence

from ..config import CAPTION_STYLES, LORA_KINDS, is_real, is_whole
from ..core_versions import FAMILIES
from ..errors import EngineError
from . import headers

REQUIRED_ATTRIBUTES = (
    "family", "label", "adapter_version", "validated_core_versions", "footprint", "noise", "sample_profiles", "bucket_step",
    "resolutions", "precision", "formats", "memory_presets", "load_test", "caption_style",
)
REQUIRED_METHODS = (
    "accepts", "load_text_encoder", "encode_captions", "load_vae", "encode_images", "decode", "load_denoiser",
    "check_contract", "blocks", "lora_targets", "sample_sigmas", "noisy_input", "target", "forward", "sample",
    "export_metadata", "move", "widen", "latent_shape", "layout",
)

SAMPLE_SETTINGS = ("steps", "cfg", "shift")
PROFILE_MEASURED = "measured"
MEASURE_KEYS = ("seconds_per_image", "date", "card_gb", "side")
PROFILE_SPEED_LORA = "speed_lora"
SPEED_LORA_KEYS = ("file", "sha256", "strength")
SHA256_HEX = 64
NO_TOKEN = -1
_ADAPTERS = {}
_INSTANCES = {}


@dataclass(frozen=True)
class Conditioning:
    context: Tensor
    mask: Tensor
    tokens: Tensor | None = None

    def rows(self):
        found = []
        for index, (context, mask) in enumerate(zip(self.context, self.mask)):
            row = {"context": context[mask]}
            if self.tokens is not None:
                row["tokens"] = self.tokens[index][self.tokens[index] != NO_TOKEN]
            found.append(row)
        return found

    def to(self, device, dtype):
        tokens = None if self.tokens is None else self.tokens.to(device)
        return Conditioning(self.context.to(device, dtype), self.mask.to(device), tokens)


def pack(rows):
    contexts = [row["context"] for row in rows]
    mask = pad_sequence([context.new_ones(len(context), dtype=torch.bool) for context in contexts], batch_first=True)
    tokens = pad_sequence([row["tokens"] for row in rows], batch_first=True, padding_value=NO_TOKEN) if "tokens" in rows[0] else None
    return Conditioning(pad_sequence(contexts, batch_first=True), mask, tokens)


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
    denoiser_sha256: str | None = None
    denoiser_file: str | None = None


@dataclass(frozen=True)
class StepMemory:
    working_mib: int
    kept_block_mib: int


class FamilyAdapter:
    family: str
    label: str
    adapter_version: str
    validated_core_versions: tuple
    footprint: Footprint
    noise: dict
    sample_profiles: dict
    bucket_step: int
    resolutions: tuple
    precision: str
    formats: tuple
    memory_presets: tuple
    load_test: LoadTestRecipe
    preset_fields: dict = {}
    lora_kinds: tuple = LORA_KINDS
    single_file: bool = False
    stored_blocks: tuple = ()
    companion_sha256: dict = {}
    recipe_settings: dict = {}
    training_lora: dict | None = None
    settings_tried: bool = False
    likeness_tried: bool = False
    offloaded_speeds: dict = {}
    working_mib: int = 4000
    kept_block_mib: int = 1400
    larger_resolutions: dict = {}
    ram_gb_min: int = 24
    base_note: str = "Choose the base file of this model, not a Turbo or distilled one."

    def accepts(self, path):
        raise NotImplementedError

    def layout(self, path):
        raise NotImplementedError

    def block_bytes(self, path):
        return headers.block_bytes(path, self.stored_blocks)

    def weight_bytes(self, path):
        return path.stat().st_size

    def load_text_encoder(self, path):
        raise NotImplementedError

    def encode_captions(self, encoder, texts):
        raise NotImplementedError

    def text_blocks(self, encoder):
        return None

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

    def widen(self, vae):
        raise NotImplementedError

    def latent_shape(self, module, batch, height, width):
        raise NotImplementedError


def running_device(module):
    places = [parameter.device for parameter in module.parameters()]
    return next((place for place in places if place.type != "cpu"), places[0])


def register(adapter_class):
    for name in REQUIRED_ATTRIBUTES:
        if not hasattr(adapter_class, name):
            raise TypeError(f"adapter {adapter_class.__name__} does not define the attribute {name}")
    for name in REQUIRED_METHODS:
        if getattr(adapter_class, name, None) is getattr(FamilyAdapter, name):
            raise TypeError(f"adapter {adapter_class.__name__} does not define the method {name}")
    if adapter_class.caption_style not in CAPTION_STYLES:
        raise TypeError(f"adapter {adapter_class.__name__} has the unknown caption style {adapter_class.caption_style}")
    if not adapter_class.sample_profiles:
        raise TypeError(f"adapter {adapter_class.__name__} defines no profile in sample_profiles")
    for name, profile in adapter_class.sample_profiles.items():
        problem = _profile_problem(profile)
        if problem:
            raise TypeError(f"adapter {adapter_class.__name__}: sample profile {name} {problem}")
    _ADAPTERS[adapter_class.family] = adapter_class
    return adapter_class


def _profile_problem(profile):
    if not isinstance(profile, dict):
        return "is not a mapping"
    unknown = sorted(set(profile) - {*SAMPLE_SETTINGS, PROFILE_MEASURED, PROFILE_SPEED_LORA})
    if unknown:
        return f"has the unknown key {unknown[0]}"
    steps, cfg, shift = (profile.get(name) for name in SAMPLE_SETTINGS)
    if not (is_whole(steps) and steps >= 1):
        return "needs steps, a whole number from 1"
    if not (is_real(cfg) and cfg >= 1):
        return "needs cfg, a number from 1"
    if not (is_real(shift) and shift > 0):
        return "needs shift, a number above 0"
    measured = profile.get(PROFILE_MEASURED)
    if measured is not None and not (
        isinstance(measured, dict) and set(measured) == set(MEASURE_KEYS)
        and is_real(measured["seconds_per_image"]) and measured["seconds_per_image"] > 0
    ):
        return f"needs a measure with exactly {', '.join(MEASURE_KEYS)} and seconds_per_image above 0"
    speed = profile.get(PROFILE_SPEED_LORA)
    if speed is not None and not _speed_lora(speed):
        return f"needs a speed LoRA with exactly {', '.join(SPEED_LORA_KEYS)}: a file name, its sha256 and a strength above 0"
    return None


def _speed_lora(speed):
    if not isinstance(speed, dict) or set(speed) != set(SPEED_LORA_KEYS):
        return False
    digest = speed["sha256"]
    named = isinstance(speed["file"], str) and speed["file"]
    hashed = isinstance(digest, str) and len(digest) == SHA256_HEX and all(char in "0123456789abcdef" for char in digest)
    return bool(named) and hashed and is_real(speed["strength"]) and speed["strength"] > 0


def sample_settings(profile):
    return {name: profile[name] for name in SAMPLE_SETTINGS}


def adapter_for(config):
    adapter = get(config.family)
    found = config.weights.denoiser.format
    if found not in adapter.formats:
        raise EngineError(
            "config",
            f"weights.denoiser.format: {found!r} is not a format of the family {config.family}, "
            f"which reads {', '.join(adapter.formats)}",
            {"key": "weights.denoiser.format"},
        )
    if config.lora.kind not in adapter.lora_kinds:
        raise EngineError(
            "config",
            f"lora.kind: PotionUI cannot load a {config.lora.kind} of the family {config.family}, "
            f"which trains {', '.join(adapter.lora_kinds)}",
            {"key": "lora.kind"},
        )
    if adapter.training_lora and config.training.training_lora is None:
        raise EngineError(
            "config", f"training.training_lora: the family {config.family} trains only with its training LoRA, {adapter.training_lora['file']}",
            {"key": "training.training_lora"},
        )
    return adapter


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
