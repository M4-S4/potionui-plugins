from pathlib import Path

import torch

from ..errors import EngineError
from . import flow_io, headers, moss_image_io
from .flow_io import AUTOENCODER
from .moss_image_io import RGB, attribute, encode_captions, load  # noqa: F401

BLOCKS = "blocks."
PATCH_KEY = "video_patch_proj"
HEADS_KEY = "final_layer.video_out"
SIGNATURE_KEYS = (f"{PATCH_KEY}.weight", "condition_proj.weight", f"{HEADS_KEY}.weight")
VIDEO_KEY = "audio_patch_proj.weight"
HEADS = 6
PROJECTIONS = ("attn.qkv_proj", "attn.out_proj", "mlp.fc1", "mlp.fc2")
FAMILY = "MiniMax-H3-Image"
NEEDED = "MiniMax-H3-Image training needs the MiniMax-H3-Image diffusion model in safetensors format, bf16 or int8 ConvRot"
TEXT_ENCODER_ROLE = "qwen3vl_32b"
TEXT_ENCODER_FILE = "MiniMax-H3 Qwen3-VL-32B"
TEXT_WIDTH = 5120
CHANNELS = 24
SIDE_MULTIPLE = 16
PIXEL_MEAN = (0.485, 0.456, 0.406)
PIXEL_STD = (0.229, 0.224, 0.225)


def _refuse(name, reason):
    return EngineError("weights", f"{name} {reason}; {NEEDED}", {"file": name})


def _checked(path):
    name = Path(path).name
    tensors = headers.strip_prefix(headers.read_header(path, _refuse), flow_io.DENOISER_PREFIXES)
    if not all(key in tensors for key in SIGNATURE_KEYS):
        raise _refuse(name, "is not a MiniMax-H3-Image diffusion model")
    if VIDEO_KEY in tensors:
        raise _refuse(name, "is the MiniMax-H3 video model")
    _dtype, (patch, _hidden) = headers.matrix(name, tensors, PATCH_KEY, _refuse)
    _dtype, (_hidden, rows) = headers.matrix(name, tensors, HEADS_KEY, _refuse)
    if rows != HEADS * patch:
        raise _refuse(name, f"does not have the {HEADS} output heads of MiniMax-H3-Image")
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
    loaded = load(path, "vae")
    module = attribute(loaded, "module", AUTOENCODER)
    attribute(loaded, "compute_dtype", AUTOENCODER)
    if getattr(getattr(module, "post_quant_conv", None), "in_channels", None) != CHANNELS or not hasattr(module, "normalize"):
        name = Path(path).name
        raise EngineError(
            "weights", f"{name} is not the autoencoder of {FAMILY}; {FAMILY} training needs its own autoencoder file", {"file": name},
        )
    if not getattr(module, "can_encode", True):
        name = Path(path).name
        raise EngineError("weights", f"{name} holds the decoder only; {FAMILY} training needs the whole autoencoder file", {"file": name})
    for needed in ("encode", "decode", "denormalize"):
        attribute(module, needed, AUTOENCODER)
    if not torch.cuda.is_available():
        moss_image_io.widen(loaded)
    return loaded


def _statistics(tensor):
    return tensor.new_tensor(PIXEL_MEAN).view(1, -1, 1, 1, 1), tensor.new_tensor(PIXEL_STD).view(1, -1, 1, 1, 1)


def _place(vae):
    return next(vae.module.parameters()).device


def encode_images(vae, pixels):
    shape = list(pixels.shape)
    if pixels.ndim != 4 or shape[1] != RGB or shape[2] % SIDE_MULTIPLE or shape[3] % SIDE_MULTIPLE:
        raise EngineError(
            "internal", f"pixels must be [batch, {RGB}, height, width] with sides in multiples of {SIDE_MULTIPLE}, got {shape}",
            {"shape": shape},
        )
    module = vae.module
    with torch.no_grad():
        frames = pixels.to(_place(vae), torch.float32)[:, :, None]
        mean, std = _statistics(frames)
        return module.normalize(module.encode((((frames + 1) / 2 - mean) / std).to(vae.compute_dtype)))[:, :, 0]


def decode(vae, latents):
    module = vae.module
    with torch.no_grad():
        frames = module.decode(module.denormalize(latents.to(_place(vae))[:, :, None]).to(vae.compute_dtype)).float()
        mean, std = _statistics(frames)
        return ((frames * std + mean) * 2 - 1)[:, :, 0].clamp(-1.0, 1.0)
