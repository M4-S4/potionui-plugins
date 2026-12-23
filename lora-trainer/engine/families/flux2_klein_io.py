from pathlib import Path

from ..config import BF16 as BF16_FORMAT
from ..errors import EngineError
from . import flow_io, headers, moss_image_io
from .moss_image_io import attribute, decode, encode_images, load  # noqa: F401

SIGNATURE_KEYS = ("double_stream_modulation_img.lin.weight", "img_in.weight")
GUIDANCE_KEY = "guidance_in.in_layer.weight"
DOUBLE_PREFIX = "double_blocks."
SINGLE_PREFIX = "single_blocks."
STREAMS = ("img", "txt")
DOUBLE_PROJECTIONS = ("attn.qkv", "attn.proj", "mlp.0", "mlp.2")
SINGLE_PROJECTIONS = ("linear1", "linear2")
BF16 = "BF16"
FORMATS = {BF16: BF16_FORMAT}
NEEDED = "FLUX.2 Klein training needs a FLUX.2 Klein diffusion model in safetensors format, bf16"
TEXT_ENCODER = "text encoder"
TEXT_ENCODER_ROLES = ("qwen3_4b",)
AUTOENCODER_TYPE = "flux2_ae"
LATENT_CHANNELS = 32


def _refuse(name, reason):
    return EngineError("weights", f"{name} {reason}; {NEEDED}", {"file": name})


def _matrix(name, tensors, key):
    dtype, widths = headers.matrix(name, tensors, key, _refuse)
    if dtype not in FORMATS:
        raise _refuse(name, f"stores {key} as {dtype}")
    return widths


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
    tensors = headers.strip_prefix(headers.read_header(path, _refuse), flow_io.DENOISER_PREFIXES)
    if not all(key in tensors for key in SIGNATURE_KEYS):
        raise _refuse(name, "is not a FLUX.2 Klein diffusion model")
    if GUIDANCE_KEY in tensors:
        raise _refuse(name, "has a distilled guidance input, which Klein has not")
    doubles = headers.count_blocks(name, tensors, DOUBLE_PREFIX, "double", _refuse)
    singles = headers.count_blocks(name, tensors, SINGLE_PREFIX, "single", _refuse)
    return name, tensors, doubles, singles


def accepts(path):
    _checked(path)


def layout(path):
    name, tensors, doubles, singles = _checked(path)
    widths = {key: _matrix(name, tensors, key) for key in _keys(doubles, singles)}
    return BF16_FORMAT, widths


def load_denoiser(path):
    accepts(path)
    return flow_io.load_denoiser(path)


def load_text_encoder(path):
    encoder = attribute(load(path, "text_encoder"), "module", TEXT_ENCODER)
    attribute(encoder, "encode", TEXT_ENCODER)
    role = attribute(encoder, "role", TEXT_ENCODER)
    if role not in TEXT_ENCODER_ROLES:
        name = Path(path).name
        raise EngineError(
            "weights",
            f"{name} is not the FLUX.2 Klein 4B text encoder; FLUX.2 Klein 4B training needs the Qwen3-4B text encoder file",
            {"file": name, "role": role},
        )
    return encoder


def load_vae(path):
    return flow_io.load_vae(path, AUTOENCODER_TYPE, "FLUX.2 Klein", LATENT_CHANNELS)


def encode_captions(encoder, texts):
    context, mask = moss_image_io.encode_captions(encoder, texts)
    kept = int(mask.any(dim=0).nonzero().max()) + 1 if mask.any() else 1
    return context[:, :kept], mask[:, :kept]
