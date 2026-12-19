import importlib
import json

from PIL import Image

from test_lora_trainer_moss_io import caption_encoder, vae_file  # noqa: F401
from test_lora_trainer_support import engine  # noqa: F401
from test_lora_trainer_tiny_run import (
    CHECKPOINTS, SAMPLE_SIDE, denoiser_128, events, finished, make_run, of_type, run,  # noqa: F401
)

PROMPTS = 2
RENDERS = "renders"


def render(run_dir, checkpoint):
    return importlib.import_module("engine.loop").main(run_dir, render=f"{CHECKPOINTS}/{checkpoint}")


def render_events(run_dir, checkpoint):
    path = run_dir / RENDERS / checkpoint / "events.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def merged(run_dir, steps):
    checkpoint = importlib.import_module("engine.checkpoint")
    return checkpoint.merge_checkpoints(run_dir, [run_dir / CHECKPOINTS / checkpoint.step_name(step) for step in steps]).name


def trained(make_run):
    run_dir = make_run(**{"training__max_steps": 4, "checkpoints__every_steps": 2, "samples__every_steps": 2})
    assert run(run_dir) == 0
    return run_dir


def test_a_merged_checkpoint_is_drawn_with_the_prompts_and_seeds_of_the_run_beside_the_run(make_run):
    run_dir = trained(make_run)
    name = merged(run_dir, (2, 4))
    before = (run_dir / "events.jsonl").read_bytes()

    assert render(run_dir, name) == 0

    found = render_events(run_dir, name)
    seeds = [event["seed"] for event in of_type(events(run_dir), "sample") if event["step"] == 4]
    drawn = of_type(found, "sample")
    assert [(event["prompt_index"], event["path"], event["seed"]) for event in drawn] == [
        (index, f"samples/{name}-{index}.png", seeds[index]) for index in range(PROMPTS)
    ]
    for event in drawn:
        with Image.open(run_dir / event["path"]) as image:
            assert image.size == (SAMPLE_SIDE, SAMPLE_SIDE)
    assert of_type(found, "finished")[-1]["status"] == "done"
    assert [event["phase"] for event in of_type(found, "phase")] == ["caching_text", "sampling"]
    assert (run_dir / "events.jsonl").read_bytes() == before
    assert finished(run_dir)["status"] == "done"


def test_drawing_a_step_checkpoint_again_gives_the_samples_drawn_during_training(make_run):
    run_dir = trained(make_run)
    first = [(run_dir / "samples" / f"step-00000004-{index}.png").read_bytes() for index in range(PROMPTS)]
    for index in range(PROMPTS):
        (run_dir / "samples" / f"step-00000004-{index}.png").unlink()

    assert render(run_dir, "step-00000004") == 0

    again = [(run_dir / "samples" / f"step-00000004-{index}.png").read_bytes() for index in range(PROMPTS)]
    assert again == first


def test_the_lora_of_the_checkpoint_is_applied(make_run):
    run_dir = trained(make_run)
    name = merged(run_dir, (2, 4))
    assert render(run_dir, "step-00000002") == 0
    assert render(run_dir, name) == 0

    drawn = {path.name: path.read_bytes() for path in (run_dir / "samples").glob("*-0.png")}
    assert len({drawn[name] for name in ("step-00000002-0.png", "step-00000004-0.png", f"{name}-0.png")}) == 3, sorted(drawn)


def test_a_checkpoint_that_does_not_exist_ends_the_render_with_an_error_and_no_sample(make_run):
    run_dir = trained(make_run)

    assert render(run_dir, "step-00000099") == 1

    found = render_events(run_dir, "step-00000099")
    assert of_type(found, "sample") == []
    assert of_type(found, "finished")[-1]["status"] == "failed"
    assert of_type(found, "error")[-1]["message"]
