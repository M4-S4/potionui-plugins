import hashlib

import pytest
import torch

from test_lora_trainer_moss_io import caption_encoder, vae_file  # noqa: F401
from test_lora_trainer_support import engine  # noqa: F401
from test_lora_trainer_tiny_run import (
    CHECKPOINTS, LORA_FILE, denoiser_128, events, finished, lora_weights, make_run, of_type, run,  # noqa: F401
)

STEPS = 4
SETTINGS = {"training__max_steps": STEPS, "checkpoints__every_steps": 1, "samples__every_steps": STEPS}


def init_of(run_dir):
    path = run_dir / CHECKPOINTS / f"step-{STEPS:08d}" / LORA_FILE
    return {"run_id": "first", "step": STEPS, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "path": str(path)}


@pytest.fixture
def first(make_run):
    run_dir = make_run("first", **SETTINGS)
    assert run(run_dir) == 0
    return run_dir


def test_a_run_started_from_a_lora_draws_first_what_that_lora_draws_and_counts_its_steps_from_one(make_run, first):
    second = make_run("second", **SETTINGS, lora__init=init_of(first), samples__at_start=True)

    assert run(second) == 0

    drawn = [(run_dir / "samples" / f"step-{step:08d}-0.png").read_bytes() for run_dir, step in ((first, STEPS), (second, 0))]
    assert drawn[0] == drawn[1]
    assert [event["step"] for event in of_type(events(second), "progress")] == list(range(1, STEPS + 1))


def test_a_run_started_from_a_lora_trains_that_lora_with_a_new_optimizer(make_run, first):
    still = make_run("still", **SETTINGS, lora__init=init_of(first), optimizer__lr=1.0e-12)
    assert run(still) == 0

    before, after = lora_weights(first, STEPS), lora_weights(still, STEPS)
    assert after.keys() == before.keys()
    assert all(torch.allclose(after[name], before[name], atol=1e-9) for name in before)


@pytest.mark.parametrize("change", [{"lora__rank": 2}, {"lora__alpha": 1.0}])
def test_a_lora_of_another_rank_or_alpha_stops_the_run_before_its_first_step(make_run, first, change):
    second = make_run("second", **SETTINGS, lora__init=init_of(first), **change)

    assert run(second) != 0
    assert finished(second)["status"] == "failed"
    assert of_type(events(second), "progress") == []


@pytest.mark.parametrize("change", [{"sha256": "0" * 64}, {"path": "/nowhere/lora.safetensors"}])
def test_a_missing_or_changed_lora_file_stops_the_run_and_says_so(make_run, first, change):
    second = make_run("second", **SETTINGS, lora__init={**init_of(first), **change})

    assert run(second) != 0
    assert "the LoRA this run starts from" in of_type(events(second), "error")[-1]["message"]
