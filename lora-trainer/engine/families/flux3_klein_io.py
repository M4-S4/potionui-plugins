from pathlib import Path

from ..errors import EngineError
from . import flow_io, headers
from .moss_image_io import decode, encode_captions, encode_images  # noqa: F401

SIGNATURE_KEYS = ("emb_in.image.weight", "txt_in.weight")
DISTILLED_PREFIX = "ref_time_in."
BLOCK_KINDS = {"content_mode_blocks.image": "image", "txt_mode_blocks": "text", "single_blocks": "joint"}
FUSED_QKV = ("qkv",)
SPLIT_QKV = ("q_proj", "k_proj", "v_proj")
PROJECTIONS = ("mlp_in", "attn_out", "mlp_out")
FAMILY = "FLUX 3 Image Klein"
NEEDED = "FLUX 3 Image Klein training needs the FLUX 3 Image Klein Base diffusion model in safetensors format, bf16 or int8 ConvRot"
TEXT_ENCODER_VARIANT = "flux3"
TEXT_ENCODER_ROLE = "flux3_qwen3vl"
TEXT_ENCODER_FILE = "Qwen3-VL-4B"
TEXT_WIDTH = 2560
VISION_PART = "visual."
AUTOENCODER_TYPE = "flux2_ae"
LATENT_CHANNELS = 32


def _refuse(name, reason):
    return EngineError("weights", f"{name} {reason}; {NEEDED}", {"file": name})


def _checked(path):
    name = Path(path).name
    tensors = headers.strip_prefix(headers.read_header(path, _refuse), flow_io.DENOISER_PREFIXES)
    if not all(key in tensors for key in SIGNATURE_KEYS) or not any(key.startswith("content_mode_blocks.") for key in tensors):
        raise _refuse(name, "is not a FLUX 3 Image Klein diffusion model")
    if any(key.startswith(DISTILLED_PREFIX) for key in tensors):
        raise _refuse(name, "is the distilled model, which cannot be trained")
    counts = {blocks: headers.count_blocks(name, tensors, f"{blocks}.", kind, _refuse) for blocks, kind in BLOCK_KINDS.items()}
    return name, tensors, counts


def accepts(path):
    _checked(path)


def layout(path):
    name, tensors, counts = _checked(path)
    attention = FUSED_QKV if any(key.endswith(".qkv.weight") for key in tensors) else SPLIT_QKV
    keys = [
        f"{blocks}.{index}.{projection}"
        for blocks, count in counts.items() for index in range(count) for projection in (*attention, *PROJECTIONS)
    ]
    return flow_io.projection_layout(name, tensors, keys, _refuse)


def load_denoiser(path):
    accepts(path)
    return flow_io.load_denoiser(path)


def _refuse_text_encoder(name, reason):
    return EngineError("weights", f"{name} {reason}; {FAMILY} training needs the {TEXT_ENCODER_FILE} text encoder file", {"file": name})


def load_text_encoder(path):
    if not any(VISION_PART in key for key in headers.read_header(path, _refuse_text_encoder)):
        raise flow_io.wrong_text_encoder(path, FAMILY, TEXT_ENCODER_FILE)
    return flow_io.load_text_encoder(path, TEXT_ENCODER_VARIANT, TEXT_ENCODER_ROLE, TEXT_WIDTH, FAMILY, TEXT_ENCODER_FILE)


def load_vae(path):
    return flow_io.load_vae(path, AUTOENCODER_TYPE, FAMILY, LATENT_CHANNELS)
