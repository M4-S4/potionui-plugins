import importlib

import torch

from test_lora_trainer_moss_io import caption_encoder, vae_file  # noqa: F401
from test_lora_trainer_support import engine  # noqa: F401
from test_lora_trainer_tiny_run import denoiser_128, events, lora_weights, make_run, of_type, run  # noqa: F401

STEPS = 4
LR = 1.0e-2


def trained(make_run, name, **changes):
    run_dir = make_run(name, training__max_steps=STEPS, optimizer__lr=LR, **changes)
    assert run(run_dir) == 0
    return run_dir, lora_weights(run_dir, STEPS)


def same(first, second):
    return first.keys() == second.keys() and all(torch.equal(first[name], second[name]) for name in first)


def delta_norm(weights):
    total = 0.0
    for key, up in weights.items():
        if key.endswith(".lora_up.weight"):
            down = weights[key.replace(".lora_up.", ".lora_down.")]
            total += ((up @ down) ** 2).sum().item()
    return total**0.5


def progress(run_dir):
    return of_type(events(run_dir), "progress")


def test_an_anchor_weight_of_zero_trains_the_same_weights_as_a_run_file_without_it(make_run):
    _plain_dir, plain = trained(make_run, "plain")
    zero_dir, zero = trained(make_run, "zero", lora__anchor_weight=0.0)
    assert same(plain, zero)
    assert all("lora_norm" not in event for event in progress(zero_dir))


def test_the_anchor_keeps_the_lora_delta_smaller_and_each_step_reports_its_norm(make_run):
    _plain_dir, plain = trained(make_run, "plain")
    anchored_dir, anchored = trained(make_run, "anchored", lora__anchor_weight=1.0e3)
    assert delta_norm(anchored) < delta_norm(plain)
    norms = [event["lora_norm"] for event in progress(anchored_dir)]
    assert len(norms) == STEPS
    assert all(norm > 0 for norm in norms)


def test_the_anchor_adds_its_gradient_once_per_step_whatever_the_accumulation(make_run, monkeypatch):
    loop = importlib.import_module("engine.loop")
    monkeypatch.setattr(loop.Run, "micro_step", lambda self, batch: sum(parameter.sum() for parameter in self.injection.parameters()))
    _single_dir, single = trained(make_run, "single", lora__anchor_weight=10.0, training__grad_accumulation=1)
    _triple_dir, triple = trained(make_run, "triple", lora__anchor_weight=10.0, training__grad_accumulation=3)
    _free_dir, free = trained(make_run, "free", training__grad_accumulation=1)
    assert same(single, triple)
    assert not same(single, free)


def test_a_rank_floor_equal_to_the_rank_trains_the_same_weights_as_a_run_file_without_it(make_run):
    _plain_dir, plain = trained(make_run, "plain", lora__rank=4)
    _full_dir, full = trained(make_run, "full", lora__rank=4, lora__rank_by_sigma=4)
    assert same(plain, full)


def test_at_full_noise_a_rank_floor_of_one_trains_only_the_first_rank_of_every_lora(make_run, monkeypatch):
    adapter = importlib.import_module("engine.families").get("moss_image")
    monkeypatch.setattr(type(adapter), "sample_sigmas", lambda self, count, generator, noise: torch.ones(count))
    _floor_dir, floor = trained(make_run, "floor", lora__rank=4, lora__rank_by_sigma=1)
    ups = [tensor for key, tensor in floor.items() if key.endswith(".lora_up.weight")]
    assert ups
    assert all(torch.count_nonzero(up[:, 1:]) == 0 for up in ups)
    assert any(torch.count_nonzero(up[:, :1]) for up in ups)


def test_the_rank_floor_is_cleared_before_the_samples_are_drawn(make_run, monkeypatch):
    lora = importlib.import_module("engine.lora")
    loop = importlib.import_module("engine.loop")
    denoise = loop.denoise
    masks = []

    def recording(adapter, module, *args):
        masks.append([wrapper.mask for wrapper in module.modules() if isinstance(wrapper, lora._LoraWrapper)])
        return denoise(adapter, module, *args)

    monkeypatch.setattr(loop, "denoise", recording)
    run_dir = make_run("sampled", training__max_steps=2, samples__every_steps=1, samples__at_start=False, lora__rank=4, lora__rank_by_sigma=1)
    assert run(run_dir) == 0
    assert masks
    assert all(found and all(mask is None for mask in found) for found in masks)
