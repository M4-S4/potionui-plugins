from pathlib import Path

import torch

from ..config import BF16 as BF16_FORMAT
from ..errors import EngineError
from . import headers, moss_image_io

DENOISER_PREFIXES = ("model.diffusion_model.", "diffusion_model.")
SIGNATURE_KEYS = ("double_stream_modulation_img.lin.weight", "img_in.weight")
GUIDANCE_KEY = "guidance_in.in_layer.weight"
DOUBLE_PREFIX = "double_blocks."
SINGLE_PREFIX = "single_blocks."
STREAMS = ("img", "txt")
DOUBLE_PROJECTIONS = ("attn.qkv", "attn.proj", "mlp.0", "mlp.2")
SINGLE_PROJECTIONS = ("linear1", "linear2")
BF16 = "BF16"
FORMATS = {BF16: BF16_FORMAT}
MATRIX_DIMENSIONS = 2
NEEDED = "FLUX.2 Klein training needs a FLUX.2 Klein diffusion model in safetensors format, bf16"
DENOISER = "diffusion model"
TEXT_ENCODER = "text encoder"
AUTOENCODER = "autoencoder"
TEXT_ENCODER_ROLES = ("qwen3_4b",)
AUTOENCODER_TYPE = "flux2_ae"


def _refuse(name, reason):
    return EngineError("weights", f"{name} {reason}; {NEEDED}", {"file": name})


def _indices(tensors, prefix):
    found = set()
    for key in tensors:
        if key.startswith(prefix):
            index = key[len(prefix):].split(".", 1)[0]
            if index.isdigit():
                found.add(int(index))
    return found


def _count(name, tensors, prefix, kind):
    indices = _indices(tensors, prefix)
    if not indices:
        raise _refuse(name, f"has no {kind} block")
    missing = sorted(set(range(max(indices) + 1)) - indices)
    if missing:
        raise _refuse(name, f"misses {kind} block {missing[0]} of its {max(indices) + 1}")
    return max(indices) + 1


def _matrix(name, tensors, key):
    entry = tensors.get(f"{key}.weight")
    if entry is None:
        raise _refuse(name, f"misses the weight of {key}")
    shape = entry.get("shape")
    if not isinstance(shape, list) or len(shape) != MATRIX_DIMENSIONS or not all(type(size) is int and size > 0 for size in shape):
        raise _refuse(name, f"stores {key} with the shape {shape}, not a matrix")
    if entry["dtype"] not in FORMATS:
        raise _refuse(name, f"stores {key} as {entry['dtype']}")
    return shape[1], shape[0]


def _keys(doubles, singles):
    for index in range(doubles):
        for stream in STREAMS:
            for projection in DOUBLE_PROJECTIONS:
                yield f"{DOUBLE_PREFIX}{index}.{stream}_{projection}"
    for index in range(singles):
        for projection in SINGLE_PROJECTIONS:
            yield f"{SINGLE_PREFIX}{index}.{projection}"


def _checked(path):
    name = Path(path).name
    tensors = headers.strip_prefix(headers.read_header(path, _refuse), DENOISER_PREFIXES)
    if not all(key in tensors for key in SIGNATURE_KEYS):
        raise _refuse(name, "is not a FLUX.2 Klein diffusion model")
    if GUIDANCE_KEY in tensors:
        raise _refuse(name, "has a distilled guidance input, which Klein has not")
    doubles = _count(name, tensors, DOUBLE_PREFIX, "double")
    singles = _count(name, tensors, SINGLE_PREFIX, "single")
    return name, tensors, doubles, singles


def accepts(path):
    _checked(path)


def layout(path):
    name, tensors, doubles, singles = _checked(path)
    widths = {key: _matrix(name, tensors, key) for key in _keys(doubles, singles)}
    return BF16_FORMAT, widths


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
    if role not in TEXT_ENCODER_ROLES:
        name = Path(path).name
        raise EngineError(
            "weights",
            f"{name} is not the FLUX.2 Klein 4B text encoder; FLUX.2 Klein 4B training needs the Qwen3-4B text encoder file",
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
            f"{name} is not the autoencoder of FLUX.2 Klein; FLUX.2 Klein training needs its 32-channel autoencoder file",
            {"file": name, "vae_type": kind},
        )
    if not torch.cuda.is_available():
        moss_image_io.widen(loaded)
    return loaded


def encode_captions(encoder, texts):
    context, mask = moss_image_io.encode_captions(encoder, texts)
    kept = int(mask.any(dim=0).nonzero().max()) + 1 if mask.any() else 1
    return context[:, :kept], mask[:, :kept]
