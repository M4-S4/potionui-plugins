import importlib
import itertools

import pytest
import torch

from test_lora_trainer_moss_io import caption_encoder, vae_file  # noqa: F401
from test_lora_trainer_support import engine  # noqa: F401
from test_lora_trainer_tiny_run import (
    CHECKPOINTS, LORA_FILE, checkpoint_steps, dataset_dir, denoiser_128, edit_config, events, finished, make_run, of_type, run,  # noqa: F401
)

PRESET = "moss-int8-12gb"
SECONDS_OF_A_MILLIHOUR = 3.6


def failure(run_dir):
    found = events(run_dir)
    assert [event["type"] for event in found][-2:] == ["error", "finished"]
    assert found[-1]["status"] == "failed"
    assert "Traceback" in (run_dir / "engine.log").read_text(encoding="utf-8")
    return found[-2]


def replace_forward(monkeypatch, behaviour):
    adapter = importlib.import_module("engine.families").get("moss_image")
    original = adapter.forward
    calls = []

    def forward(*args):
        calls.append(1)
        return behaviour(len(calls), original(*args))

    monkeypatch.setattr(adapter, "forward", forward)
    return calls


def test_a_non_finite_loss_fails_the_run_as_numeric_and_keeps_the_last_checkpoint_untouched(make_run, monkeypatch):
    run_dir = make_run(training__max_steps=6, checkpoints__every_steps=2)
    kept = {}

    def poison(count, prediction):
        if count == 5:
            kept["lora"] = (run_dir / CHECKPOINTS / "step-00000002" / LORA_FILE).read_bytes()
            return prediction * float("nan")
        return prediction

    replace_forward(monkeypatch, poison)
    assert run(run_dir) == 1
    error = failure(run_dir)
    assert error["class"] == "numeric"
    assert finished(run_dir)["step"] == 2
    assert checkpoint_steps(run_dir) == [2]
    assert (run_dir / CHECKPOINTS / "step-00000002" / LORA_FILE).read_bytes() == kept["lora"]


@pytest.mark.parametrize(("changes", "lever"), [
    ({"memory_preset__gradient_checkpointing": "none"}, "gradient checkpointing on"),
    ({"training__batch_size": 2}, "batch size 1 and gradient accumulation 4"),
    ({"training__batch_size": 1}, "bucket area smaller than 1024"),
])
def test_running_out_of_memory_fails_once_naming_the_preset_and_the_next_lever(make_run, monkeypatch, changes, lever):
    run_dir = make_run(**changes)

    def exhaust(count, prediction):
        raise torch.OutOfMemoryError("out of memory")

    calls = replace_forward(monkeypatch, exhaust)
    assert run(run_dir) == 1
    error = failure(run_dir)
    assert error["class"] == "out_of_memory"
    assert PRESET in error["message"]
    assert lever in error["message"]
    assert len(calls) == 1
    assert not (run_dir / CHECKPOINTS).exists()


def test_a_missing_image_fails_the_run_as_a_data_error_naming_the_file(make_run):
    run_dir = make_run()
    (dataset_dir(run_dir) / "0002.png").unlink()
    assert run(run_dir) == 1
    error = failure(run_dir)
    assert error["class"] == "data"
    assert "0002.png" in error["message"]


@pytest.mark.parametrize(("changes", "named"), [
    ({"family": "unknown_family"}, "unknown_family"),
    ({"lora__rank": 0}, "lora.rank"),
    ({"memory_preset__offloaded_blocks": 1, "memory_preset__compile": "blocks"}, "memory_preset.offloaded_blocks"),
])
def test_an_unknown_family_or_a_bad_config_fails_the_run_as_a_config_error(make_run, changes, named):
    run_dir = make_run()
    edit_config(run_dir, **changes)
    assert run(run_dir) == 1
    error = failure(run_dir)
    assert error["class"] == "config"
    assert named in error["message"]


def test_a_denoiser_file_the_adapter_refuses_fails_the_run_as_a_weights_error(make_run, tmp_path):
    refused = tmp_path / "not-a-model.safetensors"
    refused.write_bytes(b"not a safetensors file")
    run_dir = make_run(weights__denoiser__path=str(refused))
    assert run(run_dir) == 1
    error = failure(run_dir)
    assert error["class"] == "weights"
    assert refused.name in error["message"]


def test_a_run_ends_done_when_it_reaches_max_steps(make_run):
    run_dir = make_run(training__max_steps=3)
    assert run(run_dir) == 0
    assert (finished(run_dir)["status"], finished(run_dir)["step"]) == ("done", 3)
    assert checkpoint_steps(run_dir) == [3]


def test_a_run_ends_done_when_its_training_time_reaches_max_hours_and_a_rerun_finishes_at_once(make_run, monkeypatch):
    run_dir = make_run(training__max_steps=0, training__max_hours=0.001)
    training = importlib.import_module("engine.training")
    clock = itertools.count()
    monkeypatch.setattr(training.time, "monotonic", lambda: next(clock) * SECONDS_OF_A_MILLIHOUR / 2)
    assert run(run_dir) == 0
    assert (finished(run_dir)["status"], finished(run_dir)["step"]) == ("done", 2)
    assert of_type(events(run_dir), "progress")[0]["total"] is None
    before = len(events(run_dir))
    assert run(run_dir) == 0
    rerun = events(run_dir)[before:]
    assert [event["type"] for event in rerun] == ["started", "finished"]
    assert (rerun[0]["resumed_step"], rerun[-1]["status"], rerun[-1]["step"]) == (2, "done", 2)
