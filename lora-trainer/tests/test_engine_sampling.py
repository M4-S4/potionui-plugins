import pytest
import torch
from PIL import Image

from engine.config import Buckets, Samples
from engine.sampling import denoise, sample_side, samples_side, write_png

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


@pytest.mark.parametrize(("side", "drawn"), [(None, 1024), (768, 768), (1024, 1024), (770, 768)])
def test_the_samples_are_drawn_at_their_own_side_when_set_and_at_the_training_side_otherwise(side, drawn):
    buckets = Buckets(area=1024 * 1024, step=64, upscale=False)
    assert samples_side(buckets, Samples(**{**SAMPLES.__dict__, "side": side})) == drawn


class FakeAdapter:
    def __init__(self):
        self.calls = []

    def latent_shape(self, module, batch, height, width):
        self.calls.append(("latent_shape", module, batch, height, width))
        return (batch, 2, height // 16, width // 16)

    def sample(self, module, cond, uncond, shape, steps, cfg, shift, seed):
        self.calls.append(("sample", module, cond, uncond, shape, steps, cfg, shift, seed))
        return torch.zeros(shape)


def test_denoise_samples_the_latents_of_a_square_of_the_given_side_with_the_sample_settings():
    adapter = FakeAdapter()
    latents = denoise(adapter, "module", "cond", "uncond", 48, SAMPLES, 9)
    assert latents.shape == (1, 2, 3, 3)
    assert adapter.calls == [
        ("latent_shape", "module", 1, 48, 48),
        ("sample", "module", "cond", "uncond", (1, 2, 3, 3), 3, 2.5, 4.0, 9),
    ]


def test_the_first_labels_keep_the_seeds_of_the_run_and_later_ones_get_new_seeds_per_prompt():
    from engine.run_files import SEED_LIMIT, sample_seed

    seeds = (7, 11)
    later = [sample_seed(seeds, label) for label in range(2, 10)]

    assert [sample_seed(seeds, label) for label in range(2)] == list(seeds)
    assert len(set(later)) == len(later) and not set(later) & set(seeds)
    assert [sample_seed(seeds, label) for label in range(2, 10)] == later
    assert all(0 <= seed < SEED_LIMIT for seed in later)
    assert sample_seed((SEED_LIMIT - 1,), 1) < SEED_LIMIT


@pytest.mark.parametrize("name, label", [
    ("step-00000100-0.png", 0), ("step-00000100-12.png", 12), ("step-00000100-free-0.png", None),
    ("step-00000200-1.png", None), ("step-00000100-1.jpg", None), ("step-00000100-.png", None), ("step-00000100-².png", None),
])
def test_a_sample_label_is_the_number_after_the_name_of_its_checkpoint(name, label):
    from engine.run_files import sample_label

    assert sample_label(name, "step-00000100") == label


@pytest.mark.parametrize("present, first", [((), 2), ((0, 1), 2), ((0,), 2), ((0, 1, 5), 6), ((0, 1, 2, 3), 4)])
def test_refined_images_start_after_the_last_label_and_never_inside_the_prompts(tmp_path, present, first):
    from engine.run_files import next_label

    for label in present:
        (tmp_path / f"merged-x-{label}.png").write_bytes(b"png")
    (tmp_path / "merged-y-40.png").write_bytes(b"other checkpoint")

    assert next_label(tmp_path, "merged-x", 2) == first
