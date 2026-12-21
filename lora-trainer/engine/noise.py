import math

import torch

DOUBLE = torch.float64
EPSILON = 1e-12


def validate(count, logit_std, cutoff, uniform_ratio, grid_steps):
    if count < 1:
        raise ValueError(f"count must be at least 1, got {count}")
    if logit_std <= 0:
        raise ValueError(f"logit_std must be positive, got {logit_std}")
    if not 0 < cutoff <= 1:
        raise ValueError(f"cutoff must be in (0, 1], got {cutoff}")
    if not 0 <= uniform_ratio <= 1:
        raise ValueError(f"uniform_ratio must be in [0, 1], got {uniform_ratio}")
    if grid_steps < 1:
        raise ValueError(f"grid_steps must be at least 1, got {grid_steps}")


def lower_probability(logit_mean, logit_std, cutoff):
    if cutoff == 1:
        return 0.0
    z_lo = -math.log(cutoff / (1 - cutoff))
    return torch.special.ndtr(torch.tensor((z_lo - logit_mean) / logit_std, dtype=DOUBLE)).item()


def time_shift(sigma, shift):
    return shift * sigma / (1 + (shift - 1) * sigma)


def sample_sigmas(count, generator, logit_mean, logit_std, cutoff, uniform_ratio, grid_steps, shift=1.0):
    validate(count, logit_std, cutoff, uniform_ratio, grid_steps)
    p_lo = lower_probability(logit_mean, logit_std, cutoff)
    p = p_lo + torch.rand(count, generator=generator, dtype=DOUBLE) * (1 - p_lo)
    z = logit_mean + logit_std * torch.special.ndtri(p.clamp(max=1 - EPSILON))
    scaled = torch.sigmoid(-z) / cutoff
    if shift != 1:
        scaled = time_shift(scaled, shift)
    sigma = (torch.ceil(scaled * grid_steps) / grid_steps).clamp(1 / grid_steps, 1)
    replace = torch.rand(count, generator=generator, dtype=DOUBLE) < uniform_ratio
    uniform = torch.randint(1, grid_steps + 1, (count,), generator=generator) / grid_steps
    return torch.where(replace, uniform, sigma).to(torch.float32)


def fixed_grid(count, generator, sigmas):
    picked = torch.randint(0, len(sigmas), (count,), generator=generator)
    return torch.tensor(sigmas, dtype=torch.float32)[picked]


def draw(count, generator, noise):
    if noise.sigmas:
        return fixed_grid(count, generator, noise.sigmas)
    return sample_sigmas(
        count, generator, noise.logit_mean, noise.logit_std, noise.cutoff, noise.uniform_ratio, noise.grid_steps, noise.shift,
    )
