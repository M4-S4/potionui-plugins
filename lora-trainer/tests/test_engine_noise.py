import math
from statistics import NormalDist

import pytest
import torch

from engine.config import Noise
from engine.noise import draw as draw_noise
from engine.noise import sample_sigmas

MEAN = -1.09
STD = 0.95
CUTOFF = 0.95
GRID = 1000
DRAWS = 200000
NORMAL = NormalDist()


def make_generator(seed=7):
    generator = torch.Generator()
    generator.manual_seed(seed)
    return generator


def draw(count=64, generator=None, mean=MEAN, std=STD, cutoff=CUTOFF, ratio=0.0, grid=GRID):
    return sample_sigmas(count, generator or make_generator(), mean, std, cutoff, ratio, grid)


def logit(value):
    return math.log(value / (1 - value))


def expected_cdf(x):
    z_lo = -logit(CUTOFF)
    tail = 1 - NORMAL.cdf((z_lo - MEAN) / STD)
    return (1 - NORMAL.cdf((-logit(x * CUTOFF) - MEAN) / STD)) / tail


def test_every_sigma_is_a_float32_cpu_value_on_the_grid():
    sigmas = draw(count=5000, ratio=0.3)
    assert sigmas.dtype == torch.float32
    assert sigmas.device.type == "cpu"
    assert sigmas.shape == (5000,)
    steps = sigmas.double() * GRID
    assert torch.allclose(steps, steps.round(), atol=1e-3)
    assert steps.min() >= 1 - 1e-3
    assert steps.max() <= GRID + 1e-3


def test_the_same_seed_gives_the_same_draws():
    assert torch.equal(draw(generator=make_generator(3), ratio=0.2), draw(generator=make_generator(3), ratio=0.2))
    assert not torch.equal(draw(generator=make_generator(3)), draw(generator=make_generator(4)))


def test_a_generator_restored_with_set_state_continues_with_the_same_draws():
    generator = make_generator()
    draw(count=10, generator=generator, ratio=0.5)
    state = generator.get_state()
    first = draw(count=10, generator=generator, ratio=0.5)
    generator.set_state(state)
    assert torch.equal(draw(count=10, generator=generator, ratio=0.5), first)


def test_the_number_of_draws_does_not_depend_on_the_uniform_ratio():
    for ratio in (0.0, 0.5, 1.0):
        generator = make_generator()
        draw(count=10, generator=generator, ratio=ratio)
        reference = make_generator()
        draw(count=10, generator=reference, ratio=0.25)
        assert torch.equal(generator.get_state(), reference.get_state())


def test_the_empirical_distribution_follows_the_truncated_logit_normal():
    sigmas = draw(count=DRAWS)
    for x in (0.25, 0.5, 0.75, 0.9):
        observed = (sigmas <= x + 1e-6).double().mean().item()
        assert observed == pytest.approx(expected_cdf(x), abs=0.01)


def test_a_negative_logit_mean_biases_the_draws_toward_high_noise():
    assert draw(count=DRAWS).median().item() > 0.5


def test_a_uniform_ratio_of_one_gives_a_uniform_grid():
    sigmas = draw(count=DRAWS, ratio=1.0)
    assert sigmas.double().mean().item() == pytest.approx((GRID + 1) / (2 * GRID), abs=0.01)
    assert sigmas.min().item() < 0.01
    assert sigmas.max().item() > 0.99


def test_a_cutoff_of_one_removes_the_truncation():
    sigmas = draw(count=DRAWS, cutoff=1.0)
    observed = (sigmas <= 0.5 + 1e-6).double().mean().item()
    assert observed == pytest.approx(1 - NORMAL.cdf((-logit(0.5) - MEAN) / STD), abs=0.01)
    assert sigmas.max().item() <= 1.0


@pytest.mark.parametrize(
    "override",
    [
        {"cutoff": 0.0},
        {"cutoff": -0.1},
        {"cutoff": 1.1},
        {"ratio": -0.1},
        {"ratio": 1.1},
        {"std": 0.0},
        {"std": -1.0},
        {"grid": 0},
        {"count": 0},
    ],
)
def test_each_invalid_argument_is_refused(override):
    with pytest.raises(ValueError):
        draw(**override)


def test_a_grid_of_two_steps_sends_below_one_half_the_share_the_distribution_puts_there():
    sigmas = draw(count=DRAWS, grid=2)
    assert set(sigmas.tolist()) == {0.5, 1.0}
    assert (sigmas == 0.5).double().mean().item() == pytest.approx(expected_cdf(0.5), abs=0.01)


def config(**changes):
    return Noise(**{"sampler": "truncated_logit_normal", "logit_mean": MEAN, "logit_std": STD, "cutoff": CUTOFF, "uniform_ratio": 0.01, "grid_steps": GRID, **changes})


def test_draw_with_the_default_shift_gives_exactly_the_truncated_logit_normal_draws():
    expected = sample_sigmas(4096, make_generator(), MEAN, STD, CUTOFF, 0.01, GRID)

    assert torch.equal(draw_noise(4096, make_generator(), config()), expected)


def test_a_shift_moves_every_drawn_sigma_by_the_time_shift_of_flow_models_and_keeps_it_on_the_grid():
    shift = 3.0
    plain = sample_sigmas(4096, make_generator(), MEAN, STD, CUTOFF, 0.0, GRID).double()
    shifted = draw_noise(4096, make_generator(), config(uniform_ratio=0.0, shift=shift)).double()
    moved = shift * plain / (1 + (shift - 1) * plain)

    assert torch.all((shifted - moved).abs() <= (shift + 1) / GRID)
    assert torch.all(shifted >= plain)
    assert torch.all((shifted * GRID - torch.round(shifted * GRID)).abs() < 1e-3)


def test_a_fixed_grid_draws_only_its_sigmas_each_about_as_often():
    sigmas = (1.0, 0.8, 0.6, 0.4, 0.2, 0.05)
    drawn = draw_noise(60000, make_generator(), config(sampler="fixed_grid", sigmas=sigmas))
    found = {round(value, 6): count for value, count in zip(*[part.tolist() for part in torch.unique(drawn, return_counts=True)])}

    assert set(found) == {round(value, 6) for value in sigmas}
    assert all(abs(count - 10000) < 500 for count in found.values())
    assert drawn.dtype == torch.float32


def test_the_same_seed_gives_the_same_fixed_grid_draws():
    noise = config(sampler="fixed_grid", sigmas=(0.9, 0.3))

    assert torch.equal(draw_noise(64, make_generator(3), noise), draw_noise(64, make_generator(3), noise))
