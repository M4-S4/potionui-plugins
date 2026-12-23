from pathlib import Path

from ..errors import EngineError
from . import causal_vae, flow_io, headers
from .moss_image_io import encode_captions  # noqa: F401

BLOCKS = "blocks."
SIGNATURE_KEYS = ("txtfusion.projector.weight", "first.weight", "txtmlp.1.weight")
PROJECTIONS = ("attn.wq", "attn.wk", "attn.wv", "attn.gate", "attn.wo", "mlp.gate", "mlp.up", "mlp.down")
FAMILY = "Krea 2"
NEEDED = "Krea 2 training needs the Krea 2 Raw diffusion model in safetensors format, bf16 or int8 ConvRot"
TEXT_ENCODER_ROLE = "qwen3vl_4b"
TEXT_ENCODER_FILE = "Qwen3-VL-4B"
TEXT_WIDTH = 2560


def _refuse(name, reason):
    return EngineError("weights", f"{name} {reason}; {NEEDED}", {"file": name})


def _checked(path):
    name = Path(path).name
    tensors = headers.strip_prefix(headers.read_header(path, _refuse), flow_io.DENOISER_PREFIXES)
    if not all(key in tensors for key in SIGNATURE_KEYS):
        raise _refuse(name, "is not a Krea 2 diffusion model")
    return name, tensors, headers.count_blocks(name, tensors, BLOCKS, "main", _refuse)


def accepts(path):
    _checked(path)


def layout(path):
    name, tensors, count = _checked(path)
    keys = [f"{BLOCKS}{index}.{projection}" for index in range(count) for projection in PROJECTIONS]
    return flow_io.projection_layout(name, tensors, keys, _refuse)


def load_denoiser(path):
    accepts(path)
    return flow_io.load_denoiser(path)


def load_text_encoder(path):
    return flow_io.load_text_encoder(path, None, TEXT_ENCODER_ROLE, TEXT_WIDTH, FAMILY, TEXT_ENCODER_FILE)


def load_vae(path):
    return causal_vae.load_vae(path, causal_vae.QWEN_IMAGE, FAMILY, causal_vae.QWEN_IMAGE_FILE)


def encode_images(vae, pixels):
    return causal_vae.encode_images(vae, pixels, causal_vae.QWEN_IMAGE)


def decode(vae, latents):
    return causal_vae.decode(vae, latents, causal_vae.QWEN_IMAGE)
