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
