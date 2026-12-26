from pathlib import Path

import torch

from ..errors import EngineError
from . import flow_io, headers
from .denoiser_file import BlockList, DenoiserFile
from .flow_io import encode_captions, move, widen  # noqa: F401

PATCH_KEY = "video_patch_proj"
HEADS_KEY = "final_layer.video_out"
VIDEO_KEY = "audio_patch_proj.weight"
HEADS = 6
FAMILY = "MiniMax-H3-Image"
TEXT_ENCODER_ROLE = "qwen3vl_32b"
TEXT_ENCODER_FILE = "MiniMax-H3 Qwen3-VL-32B text encoder file"
TEXT_WIDTH = 5120
CHANNELS = 24
SIDE_MULTIPLE = 16
PIXEL_MEAN = (0.485, 0.456, 0.406)
PIXEL_STD = (0.229, 0.224, 0.225)


class H3DenoiserFile(DenoiserFile):
    def examine(self, name, tensors):
        if VIDEO_KEY in tensors:
            raise self.refuse(name, "is the MiniMax-H3 video model")
        _, (patch, _) = headers.matrix(name, tensors, PATCH_KEY, self.refuse)
        _, (_, rows) = headers.matrix(name, tensors, HEADS_KEY, self.refuse)
        if rows != HEADS * patch:
            raise self.refuse(name, f"does not have the {HEADS} output heads of {FAMILY}")


DENOISER = H3DenoiserFile(
    model=f"a {FAMILY}",
    needed=f"{FAMILY} training needs the {FAMILY} diffusion model in safetensors format, bf16 or int8 ConvRot",
    signature=(f"{PATCH_KEY}.weight", "condition_proj.weight", f"{HEADS_KEY}.weight"),
    blocks={"blocks": BlockList("main block", ("attn.qkv_proj", "attn.out_proj", "mlp.fc1", "mlp.fc2"))},
)
accepts, layout, load_denoiser = DENOISER.accepts, DENOISER.layout, DENOISER.load


def load_text_encoder(path):
    return flow_io.load_text_encoder(path, None, TEXT_ENCODER_ROLE, TEXT_WIDTH, FAMILY, TEXT_ENCODER_FILE)


def load_vae(path):
    loaded, module = flow_io.open_vae(path)
    if getattr(getattr(module, "post_quant_conv", None), "in_channels", None) != CHANNELS or not hasattr(module, "normalize"):
        raise flow_io.wrong_vae(path, FAMILY, "its own")
    if not getattr(module, "can_encode", True):
        name = Path(path).name
        raise EngineError("weights", f"{name} holds the decoder only; {FAMILY} training needs the whole autoencoder file", {"file": name})
    return flow_io.usable_vae(loaded, "encode", "decode", "denormalize")


def _statistics(tensor):
    return tensor.new_tensor(PIXEL_MEAN).view(1, -1, 1, 1, 1), tensor.new_tensor(PIXEL_STD).view(1, -1, 1, 1, 1)


def _place(vae):
    return next(vae.module.parameters()).device


def encode_images(vae, pixels):
    flow_io.check_pixels(pixels, SIDE_MULTIPLE)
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
