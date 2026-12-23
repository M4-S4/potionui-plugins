import importlib

import pytest
import torch

from safetensors.torch import load_file

from test_lora_trainer_moss_io import caption_encoder, vae_file  # noqa: F401
from test_lora_trainer_support import engine  # noqa: F401
from test_lora_trainer_tiny_run import cache_files, denoiser_128, events, lora_weights, make_run, of_type, run  # noqa: F401

STEPS = 4
BASE_LR = 1.0e-3
WARMUP = 4
ALMOST_ALWAYS = 0.999


def trained(make_run, name, **changes):
    run_dir = make_run(name, training__max_steps=STEPS, **changes)
    assert run(run_dir) == 0
    return lora_weights(run_dir, STEPS)


def same(first, second):
    return all(torch.equal(first[name], second[name]) for name in first)


@pytest.fixture
def text_lengths(make_run, monkeypatch):
    adapter = importlib.import_module("engine.families").get("moss_image")
    forward = type(adapter).forward
    seen = []

    def recording(self, module, x, sigma, cond):
        seen[-1].update(cond.mask.sum(1).tolist())
        return forward(self, module, x, sigma, cond)

    def measure(name, dropout):
        seen.append(set())
        assert run(make_run(name, training__max_steps=STEPS, dataset__caption_dropout=dropout)) == 0
        return seen[-1]

    monkeypatch.setattr(type(adapter), "forward", recording)
    return measure


def test_a_caption_dropout_close_to_one_trains_on_the_empty_caption_and_dropout_zero_never_does(text_lengths):
    dropped = text_lengths("dropped", ALMOST_ALWAYS)
    kept = text_lengths("kept", 0.0)
    assert len(dropped) == 1
    assert kept and not dropped & kept


def test_flip_feeds_mirrored_latents_so_the_weights_differ_from_a_run_without_flip(make_run):
    plain = trained(make_run, "plain", dataset__caption_dropout=0.0, dataset__flip=False)
    assert same(trained(make_run, "again", dataset__caption_dropout=0.0, dataset__flip=False), plain)
    assert not same(trained(make_run, "flipped", dataset__caption_dropout=0.0, dataset__flip=True), plain)


@pytest.mark.parametrize("accumulation", [1, 4])
def test_the_gradient_of_a_step_is_the_mean_of_its_micro_batches(make_run, monkeypatch, accumulation):
    training = importlib.import_module("engine.training")
    step = torch.optim.AdamW.step
    seen = []

    def stepped(self, *args, **kwargs):
        seen.append(self.param_groups[0]["params"][0].grad.clone())
        return step(self, *args, **kwargs)

    monkeypatch.setattr(torch.optim.AdamW, "step", stepped)
    monkeypatch.setattr(training.Trainer, "micro_step", lambda self, batch: self.injection.parameters()[0].sum())
    assert run(make_run(training__grad_accumulation=accumulation, training__max_steps=1)) == 0
    assert len(seen) == 1
    assert torch.equal(seen[0], torch.ones_like(seen[0]))


def test_the_learning_rate_follows_the_schedule_step_after_step(make_run):
    run_dir = make_run(
        optimizer__scheduler="constant_with_warmup", optimizer__warmup_steps=WARMUP, optimizer__lr=BASE_LR,
        training__max_steps=WARMUP + 2,
    )
    assert run(run_dir) == 0
    rates = [event["lr"] for event in of_type(events(run_dir), "progress")]
    assert rates[:WARMUP] == sorted(set(rates[:WARMUP]))
    assert rates[0] < BASE_LR
    assert rates[WARMUP:] == [BASE_LR, BASE_LR]


def spy(monkeypatch, method):
    adapter = importlib.import_module("engine.families").get("moss_image")
    original = getattr(type(adapter), method)
    calls = []

    def recording(self, *args):
        calls.append(args)
        return original(self, *args)

    monkeypatch.setattr(type(adapter), method, recording)
    return calls


def test_a_batch_that_mixes_a_dropped_and_a_kept_caption_masks_the_padding_of_the_shorter_one(make_run, monkeypatch):
    calls = spy(monkeypatch, "forward")
    assert run(make_run(training__max_steps=STEPS, dataset__caption_dropout=0.5)) == 0
    sums = [tuple(cond.mask.sum(1).tolist()) for _module, _x, _sigma, cond in calls]
    mixed = [pair for pair in sums if len(set(pair)) > 1]
    assert mixed
    assert {length for pair in sums for length in pair} == set(mixed[0])


@pytest.mark.parametrize("method", ["target", "noisy_input"])
def test_the_flow_target_and_the_noisy_input_get_the_cached_latents_first_and_the_noise_second(make_run, monkeypatch, method):
    calls = spy(monkeypatch, method)
    run_dir = make_run(training__max_steps=2)
    assert run(run_dir) == 0
    cached = [load_file(path)["latents"].float() for path in cache_files(run_dir, "latents")]
    assert calls
    for latents, noise, *_sigma in calls:
        assert all(any(torch.equal(row, entry) for entry in cached) for row in latents)
        assert not any(torch.equal(row, entry) for entry in cached for row in noise)


def test_a_run_whose_last_step_falls_on_the_sample_period_renders_it_once_and_ends_in_the_sampling_phase(make_run):
    run_dir = make_run(training__max_steps=STEPS, samples__every_steps=2)
    assert run(run_dir) == 0
    found = events(run_dir)
    assert [event["step"] for event in of_type(found, "sample")] == [0, 0, 2, 2, STEPS, STEPS]
    assert [event["phase"] for event in of_type(found, "phase")][-3:] == ["sampling", "training", "sampling"]
