from pathlib import Path

import torch

from ..config import BF16 as BF16_FORMAT
from ..config import INT8_CONVROT
from ..errors import EngineError
from . import headers, moss_image_io
from .moss_image_io import attribute, encode_captions, load  # noqa: F401

DENOISER_PREFIXES = ("model.diffusion_model.", "diffusion_model.")
CAPTION_KEY = "cap_embedder.1"
SIGNATURE_KEYS = (f"{CAPTION_KEY}.weight", "x_embedder.weight", "cap_pad_token")
WIDTH = 3840
BLOCK_KINDS = {"noise_refiner": "noise refiner", "context_refiner": "context refiner", "layers": "main"}
PROJECTIONS = ("attention.qkv", "attention.out", "feed_forward.w1", "feed_forward.w2", "feed_forward.w3")
BF16 = "BF16"
INT8 = "I8"
QUANTISATION_DESCRIPTOR = "comfy_quant"
NEEDED = "Z-Image training needs a Z-Image Base diffusion model in safetensors format, bf16 or int8 ConvRot with fused qkv"
DENOISER = "diffusion model"
TEXT_ENCODER = "text encoder"
AUTOENCODER = "autoencoder"
TEXT_ENCODER_VARIANT = "zimage"
TEXT_ENCODER_ROLE = "z_image_qwen3"
TEXT_WIDTH = 2560
AUTOENCODER_TYPE = "flux_ae"
LATENT_SCALE = 0.3611
LATENT_SHIFT = 0.1159


def _refuse(name, reason):
    return EngineError("weights", f"{name} {reason}; {NEEDED}", {"file": name})


def _checked(path):
    name = Path(path).name
    tensors = headers.strip_prefix(headers.read_header(path, _refuse), DENOISER_PREFIXES)
    if not all(key in tensors for key in SIGNATURE_KEYS):
        raise _refuse(name, "is not a Z-Image diffusion model")
    _, (_, width) = headers.matrix(name, tensors, CAPTION_KEY, _refuse)
    if width != WIDTH:
        raise _refuse(name, f"is {width} wide where Z-Image is {WIDTH}")
    counts = {blocks: headers.count_blocks(name, tensors, f"{blocks}.", kind, _refuse) for blocks, kind in BLOCK_KINDS.items()}
    return name, tensors, counts


def accepts(path):
    _checked(path)


def _projection(name, tensors, key):
    dtype, widths = headers.matrix(name, tensors, key, _refuse)
    if dtype == INT8 and f"{key}.{QUANTISATION_DESCRIPTOR}" not in tensors:
        raise _refuse(name, f"stores {key} as int8 without its quantisation descriptor")
    if dtype not in (BF16, INT8):
        raise _refuse(name, f"stores {key} as {dtype}")
    return dtype, widths


def layout(path):
    name, tensors, counts = _checked(path)
    found = {
        key: _projection(name, tensors, key)
        for blocks, count in counts.items() for index in range(count)
        for key in (f"{blocks}.{index}.{projection}" for projection in PROJECTIONS)
    }
    quantised = any(dtype == INT8 for dtype, _ in found.values())
    return INT8_CONVROT if quantised else BF16_FORMAT, {key: widths for key, (_, widths) in found.items()}


def load_denoiser(path):
    accepts(path)
    module = attribute(load(path, "diffusion_model"), "module", DENOISER)
    attribute(module, "compute_dtype", DENOISER)
    return module


def _load_text_encoder(path):
    from src.plugin_api.native import NativeEngineLoader

    return NativeEngineLoader(device="cpu").load(path, "text_encoder", te_variant=TEXT_ENCODER_VARIANT)


def load_text_encoder(path):
    encoder = attribute(_load_text_encoder(path), "module", TEXT_ENCODER)
    attribute(encoder, "encode", TEXT_ENCODER)
    role = attribute(encoder, "role", TEXT_ENCODER)
    if role != TEXT_ENCODER_ROLE or encoder.module.cfg.hidden_size != TEXT_WIDTH:
        name = Path(path).name
        raise EngineError(
            "weights",
            f"{name} is not the Z-Image text encoder; Z-Image training needs the Qwen3-4B text encoder file",
            {"file": name, "role": role},
        )
    return encoder


def load_vae(path):
    loaded = load(path, "vae")
    module = attribute(loaded, "module", AUTOENCODER)
    attribute(loaded, "compute_dtype", AUTOENCODER)
    attribute(module, "encode", AUTOENCODER)
    attribute(module, "decode", AUTOENCODER)
    kind = attribute(module, "vae_type", AUTOENCODER)
    if kind != AUTOENCODER_TYPE:
        name = Path(path).name
        raise EngineError(
            "weights",
            f"{name} is not the autoencoder of Z-Image; Z-Image training needs its 16-channel autoencoder file",
            {"file": name, "vae_type": kind},
        )
    if not torch.cuda.is_available():
        moss_image_io.widen(loaded)
    return loaded


def encode_images(vae, pixels):
    return (moss_image_io.encode_images(vae, pixels) - LATENT_SHIFT) * LATENT_SCALE


def decode(vae, latents):
    return moss_image_io.decode(vae, latents / LATENT_SCALE + LATENT_SHIFT)
