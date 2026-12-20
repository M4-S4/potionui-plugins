import math

import torch
from PIL import Image

HALF_RANGE = 127.5
RGB = "RGB"
PNG = "PNG"


def sample_side(buckets):
    return math.isqrt(buckets.area) // buckets.step * buckets.step


def samples_side(buckets, samples):
    side = sample_side(buckets) if samples.side is None else samples.side
    return side // buckets.step * buckets.step


def denoise(adapter, module, cond, uncond, side, samples, seed):
    shape = adapter.latent_shape(module, 1, side, side)
    return adapter.sample(module, cond, uncond, shape, samples.steps, samples.cfg, samples.shift, seed)


def write_png(pixels, path):
    data = ((pixels.float().clamp(-1, 1) + 1) * HALF_RANGE).round().to(torch.uint8).permute(1, 2, 0).cpu()
    height, width, _channels = data.shape
    Image.frombytes(RGB, (width, height), data.numpy().tobytes()).save(path, format=PNG)
