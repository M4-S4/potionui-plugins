import importlib
from types import SimpleNamespace

import torch
from PIL import Image

from test_lora_trainer_moss_io import caption_encoder, vae_file  # noqa: F401
from test_lora_trainer_support import engine  # noqa: F401
from test_lora_trainer_tiny_run import (
    SAMPLE_SIDE, checkpoint_steps, denoiser_128, edit_config, events, finished, make_run, of_type, on_call, on_progress,  # noqa: F401
    request, run,
)

FREE = "a free prompt never cached"
PROCESSOR = torch.device("cpu")


def ask(run_dir, command, payload):
    return lambda *args: importlib.import_module("engine.protocol").Control(run_dir).request(command, payload)


def samples(found):
    return [(event["step"], event.get("prompt_index"), event.get("prompt"), event["path"]) for event in of_type(found, "sample")]


def progress_lr(found):
    return {event["step"]: event["lr"] for event in of_type(found, "progress")}


def test_a_sample_command_draws_the_run_prompts_at_the_current_step_and_the_run_goes_on(make_run, monkeypatch):
    run_dir = make_run(training__max_steps=4)
    on_progress(monkeypatch, 2, ask(run_dir, "sample", {}))
    assert run(run_dir) == 0
    found = events(run_dir)
    assert samples(found) == [(2, index, None, f"samples/step-00000002-{index}.png") for index in (0, 1)]
    assert [event["phase"] for event in of_type(found, "phase")][2:] == ["training", "sampling", "training"]
    assert (finished(run_dir)["status"], finished(run_dir)["step"]) == ("done", 4)


def test_a_free_prompt_is_encoded_on_the_processor_drawn_once_under_its_own_name_and_the_encoder_let_go(make_run, caption_encoder, monkeypatch):
    io = importlib.import_module("engine.families.moss_image_io")
    placed, move = [], io.move

    def spy(component, device):
        placed.append((component is caption_encoder, torch.device(device)))
        return move(component, device)

    monkeypatch.setattr(io, "move", spy)
    run_dir = make_run(training__max_steps=3)
    assert run(run_dir) == 0
    edit_config(run_dir, training__max_steps=6)
    loads = on_call(monkeypatch, "load_text_encoder", lambda count: None)
    on_progress(monkeypatch, 4, ask(run_dir, "sample", {"prompt": FREE}))
    placed.clear()
    assert run(run_dir) == 0
    assert loads == ["load_text_encoder"]
    assert [device for is_encoder, device in placed if is_encoder] == [PROCESSOR]
    sample = of_type(events(run_dir), "sample")
    assert [(event["step"], event["prompt"], event["path"], event["seed"]) for event in sample] == [
        (4, FREE, "samples/step-00000004-free-0.png", 1),
    ]
    assert "prompt_index" not in sample[0]
    with Image.open(run_dir / sample[0]["path"]) as image:
        assert image.size == (SAMPLE_SIDE, SAMPLE_SIDE)


def test_a_free_sample_does_not_replace_one_drawn_earlier_at_the_same_step(make_run, monkeypatch):
    run_dir = make_run(training__max_steps=3)
    earlier = run_dir / "samples" / "step-00000002-free-0.png"
    earlier.parent.mkdir()
    earlier.write_bytes(b"earlier")
    on_progress(monkeypatch, 2, ask(run_dir, "sample", {"prompt": FREE}))
    assert run(run_dir) == 0
    assert earlier.read_bytes() == b"earlier"
    assert [event["path"] for event in of_type(events(run_dir), "sample")] == ["samples/step-00000002-free-1.png"]


def test_a_sample_asked_while_caching_is_drawn_once_training_begins(make_run, monkeypatch):
    run_dir = make_run(training__max_steps=2)
    on_call(monkeypatch, "encode_images", lambda count: count == 1 and ask(run_dir, "sample", {})())
    assert run(run_dir) == 0
    assert [(step, index) for step, index, prompt, path in samples(events(run_dir))] == [(0, 0), (0, 1)]


def test_a_stop_asked_with_a_sample_ends_the_run_without_drawing(make_run, monkeypatch):
    run_dir = make_run(training__max_steps=6)

    def both():
        ask(run_dir, "sample", {})()
        request(run_dir, "stop")()

    on_progress(monkeypatch, 2, both)
    assert run(run_dir) == 0
    assert samples(events(run_dir)) == []
    assert finished(run_dir)["status"] == "stopped"


def test_new_periods_take_effect_from_the_next_step(make_run, monkeypatch):
    run_dir = make_run(training__max_steps=8, checkpoints__every_steps=5)
    on_progress(monkeypatch, 1, ask(run_dir, "periods", {"checkpoint_every": 3, "sample_every": 4}))
    assert run(run_dir) == 0
    assert checkpoint_steps(run_dir) == [3, 6, 8]
    assert sorted({step for step, *rest in samples(events(run_dir))}) == [4, 8]


def test_a_sample_period_of_zero_stops_the_periodic_samples(make_run, monkeypatch):
    run_dir = make_run(training__max_steps=6, samples__every_steps=2)
    on_progress(monkeypatch, 3, ask(run_dir, "periods", {"sample_every": 0}))
    assert run(run_dir) == 0
    assert sorted({step for step, *rest in samples(events(run_dir))}) == [0, 2]


def test_periods_out_of_bounds_are_refused_with_a_warning_and_change_nothing(make_run, monkeypatch):
    run_dir = make_run(training__max_steps=6, checkpoints__every_steps=4)
    on_progress(monkeypatch, 1, ask(run_dir, "periods", {"checkpoint_every": 0, "sample_every": 2}))
    assert run(run_dir) == 0
    assert checkpoint_steps(run_dir) == [4, 6]
    assert samples(events(run_dir)) == []
    assert len(of_type(events(run_dir), "warning")) == 1


def test_a_resume_trains_with_the_learning_rate_of_the_config_it_finds(make_run, monkeypatch):
    run_dir = make_run(training__max_steps=6, checkpoints__every_steps=10, optimizer__scheduler="cosine", optimizer__warmup_steps=0)
    on_progress(monkeypatch, 3, request(run_dir, "stop"))
    assert run(run_dir) == 0
    before = progress_lr(events(run_dir))
    edit_config(run_dir, optimizer__lr=5.0e-4)
    count = len(events(run_dir))
    assert run(run_dir) == 0
    after = progress_lr(events(run_dir)[count:])
    factor = importlib.import_module("engine.optim").SCHEDULES["cosine"](SimpleNamespace(warmup_steps=0), 6)
    assert before[3] == 1.0e-3 * factor(2)
    assert after == {step: 5.0e-4 * factor(step - 1) for step in (4, 5, 6)}
