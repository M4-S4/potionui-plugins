import json
import os
import struct
from pathlib import Path

import torch

from ..config import BF16 as BF16_FORMAT
from ..config import INT8_CONVROT
from ..errors import EngineError

HEADER_SIZE_BYTES = 8
METADATA_KEY = "__metadata__"
EXCLUSIVE_PREFIX = "net."
DENOISER_PREFIXES = ("model.diffusion_model.", "diffusion_model.")
SIGNATURE_KEYS = ("shared_block_modulation.weight", "layers.0.proj.ffn_up_gate.weight")
BLOCK_PREFIX = "layers."
FUSED_QKV = ("qkv",)
SPLIT_QKV = ("q", "k", "v")
PROJECTIONS = ("o", "ffn_up_gate", "ffn_down")
FLOAT_DTYPES = ("BF16", "F16", "F32")
BF16 = "BF16"
INT8 = "I8"
QUANTISATION_DESCRIPTOR = "comfy_quant"
FORMATS = {BF16: BF16_FORMAT, INT8: INT8_CONVROT}
MATRIX_DIMENSIONS = 2
NEEDED = "MOSS-Image training needs a MOSS-Image diffusion model, Base or SFT, in safetensors format, bf16 or int8 ConvRot with fused qkv"
DENOISER = "diffusion model"
TEXT_ENCODER = "text encoder"
AUTOENCODER = "autoencoder"
TEXT_ENCODER_ROLE = "qwen35_9b"
AUTOENCODER_TYPE = "flux2_ae"
RGB = 3
SIDE_MULTIPLE = 16


def _refuse(name, reason):
    return EngineError("weights", f"{name} {reason}; {NEEDED}", {"file": name})


def _not_safetensors(name):
    return _refuse(name, "is not a safetensors file")


def _read_header(path):
    name = Path(path).name
    try:
        with open(path, "rb") as handle:
            size = os.fstat(handle.fileno()).st_size
            prefix = handle.read(HEADER_SIZE_BYTES)
            if len(prefix) < HEADER_SIZE_BYTES:
                raise _not_safetensors(name)
            (length,) = struct.unpack("<Q", prefix)
            if length > size - HEADER_SIZE_BYTES:
                raise _not_safetensors(name)
            raw = handle.read(length)
    except OSError as error:
        raise _refuse(name, f"cannot be read ({error.strerror or type(error).__name__})") from error
    try:
        header = json.loads(raw)
    except ValueError as error:
        raise _not_safetensors(name) from error
    if not isinstance(header, dict):
        raise _not_safetensors(name)
    tensors = {key: entry for key, entry in header.items() if key != METADATA_KEY}
    ends = []
    for entry in tensors.values():
        offsets = entry.get("data_offsets") if isinstance(entry, dict) else None
        if not isinstance(offsets, list) or len(offsets) != 2 or not isinstance(entry.get("dtype"), str):
            raise _not_safetensors(name)
        ends.append(offsets[1])
    if HEADER_SIZE_BYTES + length + max(ends, default=0) > size:
        raise _refuse(name, "is incomplete: its header announces more data than the file holds")
    return tensors


def _strip_prefix(tensors):
    keys = list(tensors)
    if keys and all(key.startswith(EXCLUSIVE_PREFIX) for key in keys):
        prefix = EXCLUSIVE_PREFIX
    else:
        counts = {candidate: sum(key.startswith(candidate) for key in keys) for candidate in DENOISER_PREFIXES}
        best = max(counts, key=counts.get)
        prefix = best if counts[best] else ""
    return {key[len(prefix):]: entry for key, entry in tensors.items() if key.startswith(prefix)}


def _block_indices(tensors):
    indices = set()
    for key in tensors:
        if key.startswith(BLOCK_PREFIX):
            index = key[len(BLOCK_PREFIX):].split(".", 1)[0]
            if index.isdigit():
                indices.add(int(index))
    return indices


def _check_projection(name, tensors, key):
    weight = tensors.get(f"{key}.weight")
    if weight is None:
        raise _refuse(name, f"misses the weight of {key}")
    dtype = weight["dtype"]
    if dtype == BF16 or (dtype == INT8 and f"{key}.{QUANTISATION_DESCRIPTOR}" in tensors):
        return
    if dtype == INT8:
        raise _refuse(name, f"stores {key} as int8 without its quantisation descriptor")
    raise _refuse(name, f"stores {key} as {dtype}")


def _check_block(name, tensors, index):
    prefix = f"{BLOCK_PREFIX}{index}.proj."
    split = [f"{prefix}{part}.weight" for part in SPLIT_QKV]
    attention = FUSED_QKV
    if f"{prefix}{FUSED_QKV[0]}.weight" not in tensors and all(key in tensors for key in split):
        if any(tensors[key]["dtype"] not in FLOAT_DTYPES for key in split):
            raise _refuse(name, f"has separate quantised q/k/v projections in block {index}, which the core cannot load")
        attention = SPLIT_QKV
    for projection in attention + PROJECTIONS:
        _check_projection(name, tensors, f"{prefix}{projection}")
    return attention


def _checked(path):
    name = Path(path).name
    tensors = _strip_prefix(_read_header(path))
    if not all(key in tensors for key in SIGNATURE_KEYS):
        raise _refuse(name, "is not a MOSS-Image diffusion model")
    indices = _block_indices(tensors)
    missing = sorted(set(range(max(indices) + 1)) - indices)
    if missing:
        raise _refuse(name, f"misses block {missing[0]} of its {max(indices) + 1}")
    return name, tensors, [_check_block(name, tensors, index) for index in sorted(indices)]


def accepts(path):
    _checked(path)


def _matrix(name, tensors, key):
    shape = tensors[f"{key}.weight"].get("shape")
    if not isinstance(shape, list) or len(shape) != MATRIX_DIMENSIONS or not all(type(size) is int and size > 0 for size in shape):
        raise _refuse(name, f"stores {key} with the shape {shape}, not a matrix")
    return shape


def layout(path):
    name, tensors, blocks = _checked(path)
    dtypes = set()
    widths = []
    for index, attention in enumerate(blocks):
        prefix = f"{BLOCK_PREFIX}{index}.proj."
        block = {}
        for group, parts in ((FUSED_QKV[0], attention), *((projection, (projection,)) for projection in PROJECTIONS)):
            shapes = [_matrix(name, tensors, f"{prefix}{part}") for part in parts]
            dtypes.update(tensors[f"{prefix}{part}.weight"]["dtype"] for part in parts)
            block[group] = (shapes[0][1], sum(shape[0] for shape in shapes))
        widths.append(block)
    if len(dtypes) > 1:
        raise _refuse(name, f"mixes {' and '.join(FORMATS[dtype] for dtype in sorted(dtypes))} projections")
    return FORMATS[dtypes.pop()], widths


def _attribute(owner, attribute, component):
    if not hasattr(owner, attribute):
        raise EngineError(
            "core_contract",
            f"the {component} loaded by the core has no attribute {attribute!r}",
            {"component": component, "attribute": attribute},
        )
    return getattr(owner, attribute)


def _load(path, kind):
    from src.plugin_api.native import load_native_component

    return load_native_component(path, kind)


def load_denoiser(path):
    accepts(path)
    module = _attribute(_load(path, "diffusion_model"), "module", DENOISER)
    _attribute(module, "compute_dtype", DENOISER)
    return module


def load_text_encoder(path):
    encoder = _attribute(_load(path, "text_encoder"), "module", TEXT_ENCODER)
    _attribute(encoder, "encode", TEXT_ENCODER)
    role = _attribute(encoder, "role", TEXT_ENCODER)
    if role != TEXT_ENCODER_ROLE:
        name = Path(path).name
        raise EngineError(
            "weights",
            f"{name} is not the MOSS-Image text encoder; MOSS-Image training needs the text encoder file of MOSS-Image",
            {"file": name, "role": role},
        )
    return encoder


def load_vae(path):
    loaded = _load(path, "vae")
    module = _attribute(loaded, "module", AUTOENCODER)
    _attribute(loaded, "compute_dtype", AUTOENCODER)
    _attribute(module, "encode", AUTOENCODER)
    _attribute(module, "decode", AUTOENCODER)
    kind = _attribute(module, "vae_type", AUTOENCODER)
    if kind != AUTOENCODER_TYPE:
        name = Path(path).name
        raise EngineError(
            "weights",
            f"{name} is not the autoencoder of MOSS-Image; MOSS-Image training needs its 32-channel autoencoder file",
            {"file": name, "vae_type": kind},
        )
    if not torch.cuda.is_available():
        widen(loaded)
    return loaded


def widen(vae):
    vae.module.float()
    vae.compute_dtype = torch.float32
    return vae


def move(component, device):
    placed = component if hasattr(component, "to") else _attribute(component, "module", AUTOENCODER)
    placed.to(device)
    return component


def latent_shape(channels, batch, height, width):
    return (batch, channels, height // SIDE_MULTIPLE, width // SIDE_MULTIPLE)


def encode_captions(encoder, texts):
    rows = []
    for text in texts:
        result = encoder.encode([text])
        if "context" not in result:
            raise EngineError(
                "core_contract",
                f"the {TEXT_ENCODER} loaded by the core returned no 'context'",
                {"component": TEXT_ENCODER, "attribute": "context"},
            )
        row = result["context"][0]
        given = result.get("attention_mask")
        valid = torch.ones(row.shape[0], dtype=torch.bool, device=row.device) if given is None else given[0].bool()
        rows.append((row, valid))
    length = max(row.shape[0] for row, _ in rows)
    first = rows[0][0]
    context = torch.zeros((len(rows), length, first.shape[-1]), dtype=first.dtype, device=first.device)
    mask = torch.zeros((len(rows), length), dtype=torch.bool, device=first.device)
    for index, (row, valid) in enumerate(rows):
        context[index, : row.shape[0]] = row
        mask[index, : row.shape[0]] = valid
    return context, mask


def _onto(vae, tensor):
    return tensor.to(device=next(vae.module.parameters()).device, dtype=vae.compute_dtype)


def encode_images(vae, pixels):
    shape = list(pixels.shape)
    if pixels.ndim != 4 or shape[1] != RGB or shape[2] % SIDE_MULTIPLE or shape[3] % SIDE_MULTIPLE:
        raise EngineError(
            "internal",
            f"pixels must be [batch, {RGB}, height, width] with sides in multiples of {SIDE_MULTIPLE}, got {shape}",
            {"shape": shape},
        )
    with torch.no_grad():
        return vae.module.encode(_onto(vae, pixels))


def decode(vae, latents):
    with torch.no_grad():
        return vae.module.decode(_onto(vae, latents)).float().clamp(-1.0, 1.0)
