import importlib

import pytest
import torch

from src.platform.runtime.native.arch.moss_image.model import MossImage
from src.platform.runtime.native.detect.registry import arch_registry
from src.platform.runtime.native.kernels import pick_operations
from src.platform.runtime.native.sampling.denoise_loop import denoise, schedule_from_settings
from test_lora_trainer_moss_contract import adapter  # noqa: F401
from test_lora_trainer_support import CHANNELS, TINY_MOSS_CONFIG, engine, tiny_inputs, tiny_moss  # noqa: F401

SETTINGS = next(spec.sampling_settings for spec in arch_registry.all() if spec.family == "moss_image")
SCHEDULES = [(1, 5.0), (2, 5.0), (8, 5.0), (20, 3.0), (30, 1.0), (50, 5.0), (50, 12.0), (200, 0.5), (1000, 5.0)]
SHAPE = (2, CHANNELS, 4, 4)
DEEP = 23


def deep_moss(seed=0):
    model = MossImage.from_config({**TINY_MOSS_CONFIG, "depth": DEEP}, pick_operations(torch.float32, torch.float32))
    generator = torch.Generator().manual_seed(seed)
    with torch.no_grad():
        for name, parameter in model.named_parameters():
            scale = torch.rand(parameter.shape, generator=generator) + 0.5
            parameter.copy_(scale if "norm" in name else (scale - 1.0) * 0.1)
    return model.eval().requires_grad_(False)


def conditions(lengths=(5, 3)):
    conditioning = importlib.import_module("engine.families").Conditioning
    result = []
    for seed in (3, 4):
        _x, context = tiny_inputs(seed=seed, batch=len(lengths))
        mask = torch.arange(context.shape[1])[None, :] < torch.tensor(lengths)[:, None]
        result.append(conditioning(context=context, mask=mask))
    return result


def core_sample(model, cond, uncond, steps, cfg, shift, seed, settings):
    noise = torch.randn(SHAPE, generator=torch.Generator().manual_seed(seed))

    def model_forward(x, sigma, conditioning):
        extra = {"skip_layers": conditioning["skip_layers"]} if conditioning.get("skip_layers") else {}
        return model(x, sigma, conditioning["context"], attention_mask=conditioning["attention_mask"], **extra)

    return denoise(
        model_forward, torch.zeros(SHAPE), {"context": cond.context, "attention_mask": cond.mask},
        {"context": uncond.context, "attention_mask": uncond.mask}, steps=steps,
        sampling_settings={**settings, "shift": shift}, guidance_scale=cfg, seed_noise=noise,
        cfg_zero_star=settings["cfg_zero_star"],
    )


@pytest.mark.parametrize(("steps", "shift"), SCHEDULES)
def test_the_sampling_schedule_is_the_one_the_core_uses_for_this_family(engine, steps, shift):
    found = importlib.import_module("engine.families.moss_image").moss_grid_sigmas(steps, shift)
    assert torch.equal(found, schedule_from_settings(steps, {**SETTINGS, "shift": shift}))


def test_the_same_seed_gives_the_same_finite_latents_of_the_requested_shape(adapter):
    model = tiny_moss()
    cond, uncond = conditions()
    first = adapter.sample(model, cond, uncond, SHAPE, 4, 3.0, 5.0, 11)
    assert first.shape == SHAPE
    assert torch.isfinite(first).all()
    assert torch.equal(adapter.sample(model, cond, uncond, SHAPE, 4, 3.0, 5.0, 11), first)
    assert not torch.allclose(adapter.sample(model, cond, uncond, SHAPE, 4, 3.0, 5.0, 12), first)


def test_guidance_scale_one_and_three_give_different_latents(adapter):
    model = tiny_moss()
    cond, uncond = conditions()
    plain = adapter.sample(model, cond, uncond, SHAPE, 4, 1.0, 5.0, 11)
    assert not torch.allclose(adapter.sample(model, cond, uncond, SHAPE, 4, 3.0, 5.0, 11), plain)


@pytest.mark.parametrize(("cfg", "passes"), [(1.0, 4), (3.0, 8)])
def test_guidance_scale_one_runs_no_unconditional_pass(adapter, cfg, passes):
    model = tiny_moss()
    cond, uncond = conditions()
    calls = []
    handle = model.register_forward_hook(lambda *args: calls.append(1))
    adapter.sample(model, cond, uncond, SHAPE, 4, cfg, 5.0, 11)
    handle.remove()
    assert len(calls) == passes


@pytest.mark.parametrize("cfg", [1.0, 3.0])
def test_sampling_follows_the_core_sampler_on_a_model_deep_enough_to_skip_block_22(adapter, cfg):
    model = deep_moss()
    cond, uncond = conditions()
    found = adapter.sample(model, cond, uncond, SHAPE, 6, cfg, 5.0, 11)
    torch.testing.assert_close(found, core_sample(model, cond, uncond, 6, cfg, 5.0, 11, SETTINGS), rtol=0, atol=0)


def test_the_unconditional_pass_really_skips_block_22(adapter):
    model = deep_moss()
    cond, uncond = conditions()
    found = adapter.sample(model, cond, uncond, SHAPE, 6, 3.0, 5.0, 11)
    unskipped = core_sample(model, cond, uncond, 6, 3.0, 5.0, 11, {**SETTINGS, "uncond_skip_layers": []})
    assert not torch.allclose(found, unskipped)


def test_sampling_follows_the_core_sampler_on_the_tiny_model_where_no_block_is_skipped(adapter):
    model = tiny_moss()
    cond, uncond = conditions()
    found = adapter.sample(model, cond, uncond, SHAPE, 5, 3.0, 5.0, 11)
    expected = core_sample(model, cond, uncond, 5, 3.0, 5.0, 11, {**SETTINGS, "uncond_skip_layers": []})
    torch.testing.assert_close(found, expected, rtol=0, atol=0)
