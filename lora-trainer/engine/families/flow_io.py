from pathlib import Path

import torch

from ..config import BF16 as BF16_FORMAT
from ..config import INT8_CONVROT
from ..errors import EngineError
from . import headers, moss_image_io
from .moss_image_io import attribute, load

DENOISER_PREFIXES = ("model.diffusion_model.", "diffusion_model.")
BF16 = "BF16"
INT8 = "I8"
QUANTISATION_DESCRIPTOR = "comfy_quant"
DENOISER = "diffusion model"
TEXT_ENCODER = "text encoder"
AUTOENCODER = "autoencoder"
VISION_PART = "visual."


def _projection(name, tensors, key, refuse):
    dtype, widths = headers.matrix(name, tensors, key, refuse)
    if dtype == INT8 and f"{key}.{QUANTISATION_DESCRIPTOR}" not in tensors:
        raise refuse(name, f"stores {key} as int8 without its quantisation descriptor")
    if dtype not in (BF16, INT8):
        raise refuse(name, f"stores {key} as {dtype}")
    return dtype, widths


def projection_layout(name, tensors, keys, refuse):
    found = {key: _projection(name, tensors, key, refuse) for key in keys}
    quantised = any(dtype == INT8 for dtype, _ in found.values())
    return INT8_CONVROT if quantised else BF16_FORMAT, {key: widths for key, (_, widths) in found.items()}


def load_denoiser(path):
    module = attribute(load(path, "diffusion_model"), "module", DENOISER)
    attribute(module, "compute_dtype", DENOISER)
    return module


def _load_text_encoder(path, variant):
    from src.plugin_api.native import NativeEngineLoader

    return NativeEngineLoader(device="cpu").load(path, "text_encoder", te_variant=variant)


def wrong_text_encoder(path, family, needed, role=None):
    name = Path(path).name
    return EngineError(
        "weights", f"{name} is not the {family} text encoder; {family} training needs the {needed} text encoder file",
        {"file": name, "role": role},
    )


def require_vision_part(path, family, needed):
    def refuse(name, reason):
        return EngineError("weights", f"{name} {reason}; {family} training needs the {needed} text encoder file", {"file": name})

    if not any(VISION_PART in key for key in headers.read_header(path, refuse)):
        raise wrong_text_encoder(path, family, needed)


def load_text_encoder(path, variant, role, width, family, needed):
    encoder = attribute(_load_text_encoder(path, variant), "module", TEXT_ENCODER)
    attribute(encoder, "encode", TEXT_ENCODER)
    found = attribute(encoder, "role", TEXT_ENCODER)
    if found != role or encoder.module.cfg.hidden_size != width:
        raise wrong_text_encoder(path, family, needed, found)
    return encoder


def load_vae(path, kind, family, channels):
    loaded = load(path, "vae")
    module = attribute(loaded, "module", AUTOENCODER)
    attribute(loaded, "compute_dtype", AUTOENCODER)
    attribute(module, "encode", AUTOENCODER)
    attribute(module, "decode", AUTOENCODER)
    found = attribute(module, "vae_type", AUTOENCODER)
    if found != kind:
        name = Path(path).name
        raise EngineError(
            "weights",
            f"{name} is not the autoencoder of {family}; {family} training needs its {channels}-channel autoencoder file",
            {"file": name, "vae_type": found},
        )
    if not torch.cuda.is_available():
        moss_image_io.widen(loaded)
    return loaded
