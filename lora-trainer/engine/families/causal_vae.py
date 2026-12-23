from pathlib import Path

import torch

from ..errors import EngineError
from . import moss_image_io
from .flow_io import AUTOENCODER
from .moss_image_io import attribute, load

RGB = 3


class LatentScale:
    def __init__(self, factor, mean, std):
        self.factor = factor
        self.mean = mean
        self.std = std

    @property
    def channels(self):
        return len(self.mean)

    def _statistics(self, tensor):
        return tensor.new_tensor(self.mean).view(1, -1, 1, 1), tensor.new_tensor(self.std).view(1, -1, 1, 1)

    def normalise(self, latents):
        mean, std = self._statistics(latents)
        return (latents - mean) / std

    def restore(self, latents):
        mean, std = self._statistics(latents)
        return latents * std + mean


QWEN_IMAGE_FILE = "Qwen-Image"
QWEN_IMAGE = LatentScale(
    8,
    (
        -0.7571, -0.7089, -0.9113, 0.1075, -0.1745, 0.9653, -0.1517, 1.5508,
        0.4134, -0.0715, 0.5517, -0.3632, -0.1922, -0.9497, 0.2503, -0.2921,
    ),
    (
        2.8184, 1.4541, 2.3275, 2.6558, 1.2196, 1.7708, 2.6052, 2.0743,
        3.2687, 2.1526, 2.8652, 1.5579, 1.6382, 1.1253, 2.8251, 1.9160,
    ),
)


def load_vae(path, scale, family, needed):
    loaded = load(path, "vae")
    module = attribute(loaded, "module", AUTOENCODER)
    attribute(loaded, "compute_dtype", AUTOENCODER)
    if getattr(getattr(module, "conv2", None), "in_channels", None) != scale.channels:
        name = Path(path).name
        raise EngineError(
            "weights", f"{name} is not the autoencoder of {family}; {family} training needs the {needed} autoencoder file",
            {"file": name},
        )
    attribute(module, "encode_image", AUTOENCODER)
    attribute(module, "decode_image", AUTOENCODER)
    if not torch.cuda.is_available():
        moss_image_io.widen(loaded)
    return loaded


def _onto(vae, tensor):
    return tensor.to(device=next(vae.module.parameters()).device, dtype=vae.compute_dtype)


def encode_images(vae, pixels, scale):
    shape = list(pixels.shape)
    if pixels.ndim != 4 or shape[1] != RGB or shape[2] % scale.factor or shape[3] % scale.factor:
        raise EngineError(
            "internal", f"pixels must be [batch, {RGB}, height, width] with sides in multiples of {scale.factor}, got {shape}",
            {"shape": shape},
        )
    with torch.no_grad():
        return scale.normalise(vae.module.encode_image(_onto(vae, pixels)))


def decode(vae, latents, scale):
    with torch.no_grad():
        return vae.module.decode_image(scale.restore(_onto(vae, latents)))[:, :RGB].float().clamp(-1.0, 1.0)
