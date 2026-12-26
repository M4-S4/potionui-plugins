import torch
import yaml

from test_lora_trainer_moss_io import caption_encoder, vae_file  # noqa: F401
from test_lora_trainer_support import engine  # noqa: F401
from test_lora_trainer_tiny_run import (
    denoiser_128, events, finished, lora_weights, make_run, of_type, on_progress, request, run,  # noqa: F401
)

TOTAL = 20
CUT = 10
SETTINGS = {
    "training__max_steps": TOTAL, "training__batch_size": 1, "training__grad_accumulation": 3,
    "checkpoints__every_steps": 4, "samples__every_steps": CUT, "optimizer__scheduler": "cosine",
}


def losses(found):
    return [(event["step"], event["loss"], event["loss_ema"], event["lr"]) for event in of_type(found, "progress")]


def test_a_run_stopped_at_step_ten_and_resumed_ends_with_the_lora_of_an_uninterrupted_run(make_run, monkeypatch):
    whole = make_run("whole", **SETTINGS)
    assert run(whole) == 0
    cut = make_run("cut", **SETTINGS)
    on_progress(monkeypatch, CUT, request(cut, "stop"))
    assert run(cut) == 0
    assert (finished(cut)["status"], finished(cut)["step"]) == ("stopped", CUT)
    before = len(events(cut))
    assert run(cut) == 0
    resumed = events(cut)[before:]
    assert resumed[0]["resumed_step"] == CUT
    assert (finished(cut)["status"], finished(cut)["step"]) == ("done", TOTAL)
    assert losses(resumed) == losses(events(whole))[CUT:]
    assert [event["step"] for event in of_type(resumed, "sample")] == [TOTAL, TOTAL]
    expected, found = lora_weights(whole, TOTAL), lora_weights(cut, TOTAL)
    assert found.keys() == expected.keys()
    assert all(torch.equal(found[name], expected[name]) for name in expected)


def test_a_finished_run_given_more_steps_ends_with_the_lora_of_a_run_of_that_length(make_run):
    settings = {**SETTINGS, "optimizer__scheduler": "constant", "samples__every_steps": 0, "checkpoints__keep_optimizer": False}
    whole = make_run("whole", **settings)
    assert run(whole) == 0
    grown = make_run("grown", **{**settings, "training__max_steps": CUT})
    assert run(grown) == 0
    assert (finished(grown)["status"], finished(grown)["step"]) == ("done", CUT)

    config = grown / "config.yaml"
    content = yaml.safe_load(config.read_text(encoding="utf-8"))
    content["training"]["max_steps"] = TOTAL
    config.write_text(yaml.safe_dump(content), encoding="utf-8")
    assert run(grown) == 0

    assert (finished(grown)["status"], finished(grown)["step"]) == ("done", TOTAL)
    expected, found = lora_weights(whole, TOTAL), lora_weights(grown, TOTAL)
    assert all(torch.equal(found[name], expected[name]) for name in expected)


def test_a_rerun_of_a_finished_run_finishes_at_once_with_done(make_run):
    run_dir = make_run(training__max_steps=2)
    assert run(run_dir) == 0
    before = len(events(run_dir))
    assert run(run_dir) == 0
    assert [(event["type"], event.get("status")) for event in events(run_dir)[before:]] == [("started", None), ("finished", "done")]
