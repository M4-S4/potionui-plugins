import importlib

import pytest
import torch
import yaml
from safetensors.torch import load_file

from test_lora_trainer_moss_io import caption_encoder, vae_file  # noqa: F401
from test_lora_trainer_support import engine  # noqa: F401
from test_lora_trainer_tiny_run import (
    CHECKPOINTS, denoiser_128, events, finished, lora_weights, make_run, of_type, on_progress, request, run,  # noqa: F401
)

STEPS = 6
DECAY = 0.5
LIVE_FILE = "live.safetensors"
SETTINGS = {
    "training__max_steps": STEPS, "training__batch_size": 1, "optimizer__lr": 1.0e-2, "checkpoints__every_steps": 1,
    "checkpoints__keep_optimizer": True, "samples__every_steps": 0,
}
AVERAGED = {**SETTINGS, "training__ema_decay": DECAY}


def live_file(run_dir, step):
    return run_dir / CHECKPOINTS / f"step-{step:08d}" / LIVE_FILE


def live_weights(run_dir, step):
    return load_file(live_file(run_dir, step))


def trained(run_dir):
    assert run(run_dir) == 0
    assert finished(run_dir)["status"] == "done"
    return run_dir


def same(first, second):
    return first.keys() == second.keys() and all(torch.equal(first[name], second[name]) for name in first)


def shown_at_each_image(monkeypatch):
    drawing = importlib.import_module("engine.drawing")
    lora = importlib.import_module("engine.lora")
    denoise, shown = drawing.denoise, []

    def recording(adapter, module, *args):
        shown.append([
            tensor.detach().clone() for wrapper in module.modules() if isinstance(wrapper, lora._LoraWrapper)
            for pair in wrapper.pairs() for tensor in pair.tensors().values()
        ])
        return denoise(adapter, module, *args)

    monkeypatch.setattr(drawing, "denoise", recording)
    return shown


def holds(shown, state):
    kept = [tensor for name, tensor in state.items() if not name.endswith(".alpha")]
    return len(shown) == len(kept) and all(any(torch.equal(tensor, other) for other in kept) for tensor in shown)


def test_a_decay_of_zero_trains_the_weights_of_a_run_file_without_it_and_writes_no_second_file(make_run):
    plain, zero = trained(make_run("plain", **SETTINGS)), trained(make_run("zero", **SETTINGS, training__ema_decay=0.0))

    assert same(lora_weights(plain, STEPS), lora_weights(zero, STEPS))
    assert not live_file(zero, STEPS).exists()


def test_the_average_leaves_the_training_alone_and_keeps_its_weights_beside_the_averaged_ones(make_run):
    plain, averaged = trained(make_run("plain", **SETTINGS)), trained(make_run("averaged", **AVERAGED))

    for step in range(1, STEPS + 1):
        assert same(live_weights(averaged, step), lora_weights(plain, step))
    assert not same(lora_weights(averaged, STEPS), lora_weights(plain, STEPS))


def test_each_checkpoint_holds_the_bias_corrected_average_of_the_steps_done(make_run):
    averaged = trained(make_run("averaged", **AVERAGED))
    lives = [live_weights(averaged, step) for step in range(1, STEPS + 1)]

    for step in range(1, STEPS + 1):
        weights = [DECAY ** (step - done) for done in range(1, step + 1)]
        found = lora_weights(averaged, step)
        for name, tensor in found.items():
            expected = sum(weight * live[name].double() for weight, live in zip(weights, lives)) / sum(weights)
            torch.testing.assert_close(tensor.double(), expected, rtol=1e-5, atol=1e-7)


@pytest.mark.parametrize("cut", [1, 4])
def test_a_run_stopped_and_resumed_ends_with_the_average_of_an_uninterrupted_run(make_run, monkeypatch, cut):
    settings = {**AVERAGED, "checkpoints__every_steps": STEPS, "checkpoints__keep_optimizer": False}
    whole = trained(make_run("whole", **settings))
    stopped = make_run("cut", **settings)
    on_progress(monkeypatch, cut, request(stopped, "stop"))
    assert run(stopped) == 0
    assert (finished(stopped)["status"], finished(stopped)["step"]) == ("stopped", cut)

    trained(stopped)

    assert same(lora_weights(stopped, STEPS), lora_weights(whole, STEPS))
    assert same(live_weights(stopped, STEPS), live_weights(whole, STEPS))


def test_only_the_last_checkpoint_keeps_the_weights_to_resume_from_when_the_optimizer_does(make_run):
    averaged = trained(make_run("averaged", **{**AVERAGED, "checkpoints__keep_optimizer": False}))

    assert [step for step in range(1, STEPS + 1) if live_file(averaged, step).exists()] == [STEPS]


def test_the_samples_show_the_averaged_weights_and_the_training_goes_on_from_its_own(make_run, monkeypatch):
    shown = shown_at_each_image(monkeypatch)
    quiet = trained(make_run("quiet", **AVERAGED))
    assert shown == []

    drawn = trained(make_run("drawn", **{**AVERAGED, "samples__every_steps": 2, "samples__at_start": False}))

    steps = [event["step"] for event in of_type(events(drawn), "sample")]
    assert steps == [2, 2, 4, 4, 6, 6]
    assert all(holds(weights, lora_weights(drawn, step)) for step, weights in zip(steps, shown, strict=True))
    assert same(lora_weights(drawn, STEPS), lora_weights(quiet, STEPS))
    assert same(live_weights(drawn, STEPS), live_weights(quiet, STEPS))


def test_a_run_stopped_while_its_samples_are_drawn_saves_each_set_of_weights_in_its_own_file(make_run, monkeypatch):
    settings = {**AVERAGED, "checkpoints__every_steps": STEPS}
    whole = trained(make_run("whole", **{**AVERAGED}))
    stopped = make_run("cut", **{**settings, "samples__every_steps": 3, "samples__at_start": False})
    drawing = importlib.import_module("engine.drawing")
    denoise = drawing.denoise

    def stopping(*args):
        request(stopped, "stop")()
        return denoise(*args)

    monkeypatch.setattr(drawing, "denoise", stopping)
    assert run(stopped) == 0
    assert (finished(stopped)["status"], finished(stopped)["step"]) == ("stopped", 3)

    assert same(lora_weights(stopped, 3), lora_weights(whole, 3))
    assert same(live_weights(stopped, 3), live_weights(whole, 3))


def test_a_finished_averaged_run_given_more_steps_ends_like_a_run_of_that_length(make_run):
    settings = {**AVERAGED, "optimizer__scheduler": "constant", "checkpoints__keep_optimizer": False}
    whole = trained(make_run("whole", **settings))
    grown = trained(make_run("grown", **{**settings, "training__max_steps": 3}))
    config = grown / "config.yaml"
    content = yaml.safe_load(config.read_text(encoding="utf-8"))
    content["training"]["max_steps"] = STEPS
    config.write_text(yaml.safe_dump(content), encoding="utf-8")

    trained(grown)

    assert same(lora_weights(grown, STEPS), lora_weights(whole, STEPS))
