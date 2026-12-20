import os
import shutil
import subprocess
import sys

import pytest

from test_lora_trainer_moss_io import caption_encoder, vae_file  # noqa: F401
from test_lora_trainer_support import PLUGIN_ROOT, REPO_ROOT, engine  # noqa: F401
from test_lora_trainer_tiny_run import (
    CACHE, CONFIG_FILE, checkpoint_steps, denoiser_128, events, make_run, of_type, run,  # noqa: F401
)

STEPS = 2
TIMEOUT_S = 240


def launch(run_dir, folder):
    environment = {**os.environ, "PYTHONPATH": os.pathsep.join((str(PLUGIN_ROOT), str(REPO_ROOT)))}
    return subprocess.run(
        [sys.executable, "-m", "engine", "--run-dir", str(run_dir)],
        cwd=folder, env=environment, capture_output=True, text=True, timeout=TIMEOUT_S,
    )


@pytest.fixture
def cached_run(make_run, tmp_path):
    filler = make_run("filler", training__max_steps=1)
    assert run(filler) == 0
    fresh = make_run("fresh", training__max_steps=STEPS, samples__every_steps=STEPS, checkpoints__every_steps=STEPS)
    shutil.copytree(filler / CACHE, fresh / CACHE)
    assert not (tmp_path / "text_encoder.safetensors").exists()
    return fresh


def test_the_command_line_runs_a_complete_run_on_filled_text_caches_without_a_text_encoder_file(cached_run, tmp_path):
    folder = tmp_path / "elsewhere"
    folder.mkdir()
    done = launch(cached_run, folder)
    assert done.returncode == 0, (cached_run / "engine.log").read_text(encoding="utf-8")[-2000:]
    found = events(cached_run)
    assert found[0]["type"] == "started"
    assert found[0]["pid"] != os.getpid()
    assert (found[-1]["type"], found[-1]["status"], found[-1]["step"]) == ("finished", "done", STEPS)
    assert [event["step"] for event in of_type(found, "sample")] == [0, 0, STEPS, STEPS]
    assert checkpoint_steps(cached_run) == [STEPS]


def test_the_command_line_exits_with_one_when_the_run_fails(tmp_path):
    (tmp_path / CONFIG_FILE).write_text("schema: 1\n", encoding="utf-8")
    done = launch(tmp_path, tmp_path)
    assert done.returncode == 1
    assert [(event["type"], event.get("class")) for event in events(tmp_path)] == [("error", "config"), ("finished", None)]
