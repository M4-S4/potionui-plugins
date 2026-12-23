from dataclasses import dataclass

import torch

from . import flow_io


@dataclass(frozen=True)
class CausalVae:
    file: str
    factor: int
    mean: tuple
    std: tuple

    def _statistics(self, tensor):
        return tensor.new_tensor(self.mean).view(1, -1, 1, 1), tensor.new_tensor(self.std).view(1, -1, 1, 1)

    def load(self, path, family):
        loaded, module = flow_io.open_vae(path)
        if getattr(getattr(module, "conv2", None), "in_channels", None) != len(self.mean):
            raise flow_io.wrong_vae(path, family, f"the {self.file}")
        return flow_io.usable_vae(loaded, "encode_image", "decode_image")

    def encode_images(self, vae, pixels):
        flow_io.check_pixels(pixels, self.factor)
        with torch.no_grad():
            latents = vae.module.encode_image(flow_io.placed_like(vae, pixels))
            mean, std = self._statistics(latents)
            return (latents - mean) / std

    def decode(self, vae, latents):
        with torch.no_grad():
            placed = flow_io.placed_like(vae, latents)
            mean, std = self._statistics(placed)
            return vae.module.decode_image(placed * std + mean)[:, :flow_io.RGB].float().clamp(-1.0, 1.0)


QWEN_IMAGE = CausalVae(
    "Qwen-Image",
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
