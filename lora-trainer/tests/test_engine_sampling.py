import pytest
import torch
from PIL import Image

from engine.config import Buckets, Samples
from engine.sampling import render, sample_side, write_png

SAMPLES = Samples(every_steps=10, steps=3, cfg=2.5, shift=4.0, prompts=("a",), seeds=(9,))


def test_a_written_png_reads_back_with_the_size_and_the_colours_of_the_pixels(tmp_path):
    pixels = torch.tensor([-1.0, 0.0, 1.0, 0.5]).repeat(3, 2, 1)
    pixels[1] = -pixels[1]
    write_png(pixels, tmp_path / "picture.png")
    with Image.open(tmp_path / "picture.png") as image:
        assert (image.format, image.mode, image.size) == ("PNG", "RGB", (4, 2))
        assert [image.getpixel((column, 1)) for column in range(4)] == [(0, 255, 0), (128, 128, 128), (255, 0, 255), (191, 64, 191)]


def test_pixels_beyond_minus_one_and_one_are_written_as_black_and_white(tmp_path):
    write_png(torch.tensor([-3.0, 3.0]).repeat(3, 1, 1), tmp_path / "picture.png")
    with Image.open(tmp_path / "picture.png") as image:
        assert [image.getpixel((column, 0)) for column in range(2)] == [(0, 0, 0), (255, 255, 255)]


@pytest.mark.parametrize(("area", "step", "side"), [(1024, 16, 32), (1048576, 64, 1024), (1000, 16, 16), (1500000, 64, 1216)])
def test_the_sample_side_is_the_largest_multiple_of_the_step_not_above_the_square_root_of_the_area(area, step, side):
    assert sample_side(Buckets(area=area, step=step, upscale=False)) == side


class FakeAdapter:
    def __init__(self):
        self.calls = []

    def latent_shape(self, module, batch, height, width):
        self.calls.append(("latent_shape", module, batch, height, width))
        return (batch, 2, height // 16, width // 16)

    def sample(self, module, cond, uncond, shape, steps, cfg, shift, seed):
        self.calls.append(("sample", module, cond, uncond, shape, steps, cfg, shift, seed))
        return torch.zeros(shape)

    def decode(self, vae, latents):
        self.calls.append(("decode", vae, tuple(latents.shape)))
        return torch.zeros(latents.shape[0], 3, latents.shape[2] * 16, latents.shape[3] * 16)


def test_render_samples_a_square_of_the_given_side_with_the_sample_settings_and_decodes_it():
    adapter = FakeAdapter()
    pixels = render(adapter, "module", "vae", "cond", "uncond", 48, SAMPLES, 9)
    assert pixels.shape == (3, 48, 48)
    assert adapter.calls == [
        ("latent_shape", "module", 1, 48, 48),
        ("sample", "module", "cond", "uncond", (1, 2, 3, 3), 3, 2.5, 4.0, 9),
        ("decode", "vae", (1, 2, 3, 3)),
    ]
