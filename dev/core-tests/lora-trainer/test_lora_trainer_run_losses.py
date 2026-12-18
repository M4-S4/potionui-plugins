import json

import pytest

from test_lora_trainer_moss_io import caption_encoder, vae_file  # noqa: F401
from test_lora_trainer_support import engine  # noqa: F401
from test_lora_trainer_tiny_run import IMAGES, denoiser_128, events, make_run, of_type, on_progress, request, run  # noqa: F401

STEPS = 4
SAMPLES_PER_STEP = 4
LOSS_FILE = "loss.jsonl"
CUT = 2
SETTINGS = {"training__max_steps": 4, "checkpoints__every_steps": 2, "training__grad_accumulation": 1}


def loss_lines(run_dir):
    return [json.loads(line) for line in (run_dir / LOSS_FILE).read_text(encoding="utf-8").splitlines()]


def test_each_sample_of_each_step_is_logged_with_its_image_noise_level_and_loss_and_they_average_to_the_step_loss(make_run):
    run_dir = make_run(training__max_steps=STEPS)
    assert run(run_dir) == 0
    lines = loss_lines(run_dir)
    assert [line["step"] for line in lines] == [step for step in range(1, STEPS + 1) for _ in range(SAMPLES_PER_STEP)]
    assert {line["file"] for line in lines} <= set(IMAGES)
    assert all(0 < line["sigma"] <= 1 and line["loss"] >= 0 for line in lines)
    for event in of_type(events(run_dir), "progress"):
        mine = [line["loss"] for line in lines if line["step"] == event["step"]]
        assert sum(mine) / len(mine) == pytest.approx(event["loss"], rel=1e-5)
    assert all(event["type"] != "loss" and "file" not in event for event in events(run_dir))


def test_a_resumed_run_drops_the_samples_after_its_checkpoint_and_ends_with_the_log_of_an_uninterrupted_run(make_run, monkeypatch):
    whole = make_run("whole", **SETTINGS)
    assert run(whole) == 0
    cut = make_run("cut", **SETTINGS)
    on_progress(monkeypatch, CUT, request(cut, "stop"))
    assert run(cut) == 0
    with open(cut / LOSS_FILE, "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"step": CUT + 1, "file": "lost.png", "sigma": 0.5, "loss": 9.0}) + "\n")
    assert run(cut) == 0
    assert loss_lines(cut) == loss_lines(whole)


def test_a_new_run_in_a_folder_without_checkpoint_starts_a_fresh_log(make_run):
    run_dir = make_run(training__max_steps=1)
    (run_dir / LOSS_FILE).write_text(json.dumps({"step": 7, "file": "old.png", "sigma": 0.5, "loss": 1.0}) + "\n", encoding="utf-8")
    assert run(run_dir) == 0
    assert {line["step"] for line in loss_lines(run_dir)} == {1}
