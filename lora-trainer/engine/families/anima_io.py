import re
from pathlib import Path

import torch

from ..errors import EngineError
from . import flow_io, headers, moss_image_io, pack
from .moss_image_io import attribute, load

TOKEN_EMBEDDING = "llm_adapter.embed"
SIGNATURE_KEYS = (f"{TOKEN_EMBEDDING}.weight", "llm_adapter.blocks.0.cross_attn.q_proj.weight", "x_embedder.proj.1.weight")
EXCLUSIVE_PREFIX = "net."
PROJECTIONS = (
    *(f"{attention}.{name}" for attention in ("self_attn", "cross_attn") for name in ("q_proj", "k_proj", "v_proj", "output_proj")),
    "mlp.layer1", "mlp.layer2",
)
FAMILY = "Anima"
NEEDED = "Anima training needs the Anima Base diffusion model in safetensors format, bf16 or int8 ConvRot"
TEXT_ENCODER_ROLE = "qwen3_06b"
TEXT_ENCODER_FILE = "Qwen3-0.6B"
TEXT_WIDTH = 1024
TOKENS = "t5xxl_ids"
RGB = 3
SIDE_MULTIPLE = 8
LATENTS_MEAN = (
    -0.7571, -0.7089, -0.9113, 0.1075, -0.1745, 0.9653, -0.1517, 1.5508,
    0.4134, -0.0715, 0.5517, -0.3632, -0.1922, -0.9497, 0.2503, -0.2921,
)
LATENTS_STD = (
    2.8184, 1.4541, 2.3275, 2.6558, 1.2196, 1.7708, 2.6052, 2.0743,
    3.2687, 2.1526, 2.8652, 1.5579, 1.6382, 1.1253, 2.8251, 1.9160,
)
WEIGHT_SYNTAX = re.compile(r"\\?([()\[\]])")


def _refuse(name, reason):
    return EngineError("weights", f"{name} {reason}; {NEEDED}", {"file": name})


def _checked(path):
    name = Path(path).name
    tensors = headers.strip_prefix(headers.read_header(path, _refuse), flow_io.DENOISER_PREFIXES, EXCLUSIVE_PREFIX)
    if not all(key in tensors for key in SIGNATURE_KEYS):
        raise _refuse(name, "is not an Anima diffusion model")
    return name, tensors, headers.count_blocks(name, tensors, "blocks.", "main", _refuse)


def accepts(path):
    _checked(path)


def layout(path):
    name, tensors, count = _checked(path)
    keys = [f"blocks.{index}.{projection}" for index in range(count) for projection in PROJECTIONS]
    return flow_io.projection_layout(name, tensors, keys, _refuse)


def load_denoiser(path):
    accepts(path)
    return flow_io.load_denoiser(path)


def load_text_encoder(path):
    return flow_io.load_text_encoder(path, None, TEXT_ENCODER_ROLE, TEXT_WIDTH, FAMILY, TEXT_ENCODER_FILE)


def literal(text):
    return WEIGHT_SYNTAX.sub(r"\\\1", text)


def encode_captions(encoder, texts):
    rows = []
    for text in texts:
        result = encoder.encode([literal(text)])
        for name in ("context", TOKENS):
            if name not in result:
                raise EngineError(
                    "core_contract", f"the {flow_io.TEXT_ENCODER} loaded by the core returned no {name!r}",
                    {"component": flow_io.TEXT_ENCODER, "attribute": name},
                )
        rows.append({"context": result["context"][0], "tokens": result[TOKENS][0]})
    packed = pack(rows)
    return packed.context, packed.mask, packed.tokens


def load_vae(path):
    loaded = load(path, "vae")
    module = attribute(loaded, "module", flow_io.AUTOENCODER)
    attribute(loaded, "compute_dtype", flow_io.AUTOENCODER)
    if getattr(getattr(module, "conv2", None), "in_channels", None) != len(LATENTS_MEAN):
        name = Path(path).name
        raise EngineError(
            "weights", f"{name} is not the autoencoder of {FAMILY}; {FAMILY} training needs the Qwen-Image autoencoder file",
            {"file": name},
        )
    attribute(module, "encode_image", flow_io.AUTOENCODER)
    attribute(module, "decode_image", flow_io.AUTOENCODER)
    if not torch.cuda.is_available():
        moss_image_io.widen(loaded)
    return loaded


def _scale(tensor):
    return tensor.new_tensor(LATENTS_MEAN).view(1, -1, 1, 1), tensor.new_tensor(LATENTS_STD).view(1, -1, 1, 1)


def _onto(vae, tensor):
    return tensor.to(device=next(vae.module.parameters()).device, dtype=vae.compute_dtype)


def encode_images(vae, pixels):
    shape = list(pixels.shape)
    if pixels.ndim != 4 or shape[1] != RGB or shape[2] % SIDE_MULTIPLE or shape[3] % SIDE_MULTIPLE:
        raise EngineError(
            "internal", f"pixels must be [batch, {RGB}, height, width] with sides in multiples of {SIDE_MULTIPLE}, got {shape}",
            {"shape": shape},
        )
    with torch.no_grad():
        latents = vae.module.encode_image(_onto(vae, pixels))
    mean, std = _scale(latents)
    return (latents - mean) / std


def decode(vae, latents):
    placed = _onto(vae, latents)
    mean, std = _scale(placed)
    with torch.no_grad():
        return vae.module.decode_image(placed * std + mean).float().clamp(-1.0, 1.0)
