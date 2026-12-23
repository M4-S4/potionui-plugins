from pathlib import Path

from ..errors import EngineError
from . import flow_io, headers, moss_image_io
from .moss_image_io import encode_captions  # noqa: F401

CAPTION_KEY = "cap_embedder.1"
SIGNATURE_KEYS = (f"{CAPTION_KEY}.weight", "x_embedder.weight", "cap_pad_token")
WIDTH = 3840
BLOCK_KINDS = {"noise_refiner": "noise refiner", "context_refiner": "context refiner", "layers": "main"}
PROJECTIONS = ("attention.qkv", "attention.out", "feed_forward.w1", "feed_forward.w2", "feed_forward.w3")
FAMILY = "Z-Image"
NEEDED = "Z-Image training needs a Z-Image Base diffusion model in safetensors format, bf16 or int8 ConvRot with fused qkv"
TEXT_ENCODER_VARIANT = "zimage"
TEXT_ENCODER_ROLE = "z_image_qwen3"
TEXT_ENCODER_FILE = "Qwen3-4B"
TEXT_WIDTH = 2560
AUTOENCODER_TYPE = "flux_ae"
LATENT_CHANNELS = 16
LATENT_SCALE = 0.3611
LATENT_SHIFT = 0.1159


def _refuse(name, reason):
    return EngineError("weights", f"{name} {reason}; {NEEDED}", {"file": name})


def _checked(path):
    name = Path(path).name
    tensors = headers.strip_prefix(headers.read_header(path, _refuse), flow_io.DENOISER_PREFIXES)
    if not all(key in tensors for key in SIGNATURE_KEYS):
        raise _refuse(name, "is not a Z-Image diffusion model")
    _, (_, width) = headers.matrix(name, tensors, CAPTION_KEY, _refuse)
    if width != WIDTH:
        raise _refuse(name, f"is {width} wide where Z-Image is {WIDTH}")
    counts = {blocks: headers.count_blocks(name, tensors, f"{blocks}.", kind, _refuse) for blocks, kind in BLOCK_KINDS.items()}
    return name, tensors, counts


def accepts(path):
    _checked(path)


def layout(path):
    name, tensors, counts = _checked(path)
    keys = [
        f"{blocks}.{index}.{projection}" for blocks, count in counts.items() for index in range(count) for projection in PROJECTIONS
    ]
    return flow_io.projection_layout(name, tensors, keys, _refuse)


def load_denoiser(path):
    accepts(path)
    return flow_io.load_denoiser(path)


def load_text_encoder(path):
    return flow_io.load_text_encoder(path, TEXT_ENCODER_VARIANT, TEXT_ENCODER_ROLE, TEXT_WIDTH, FAMILY, TEXT_ENCODER_FILE)


def load_vae(path):
    return flow_io.load_vae(path, AUTOENCODER_TYPE, FAMILY, LATENT_CHANNELS)


def encode_images(vae, pixels):
    return (moss_image_io.encode_images(vae, pixels) - LATENT_SHIFT) * LATENT_SCALE


def decode(vae, latents):
    return moss_image_io.decode(vae, latents / LATENT_SCALE + LATENT_SHIFT)
