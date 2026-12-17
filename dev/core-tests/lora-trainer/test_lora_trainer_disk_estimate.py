import dataclasses
import importlib

import pytest

from test_lora_trainer_moss_io import caption_encoder, vae_file  # noqa: F401
from test_lora_trainer_support import TEXT_DIM, engine  # noqa: F401
from test_lora_trainer_tiny_run import CONFIG_FILE, denoiser_128, make_run, run  # noqa: F401

STEPS = 6
FACTOR = 1.4


def written_bytes(run_dir):
    return sum(path.stat().st_size for path in run_dir.rglob("*") if path.is_file())


def estimated_bytes(run_dir):
    config = importlib.import_module("engine.config").load_config(run_dir / CONFIG_FILE)
    items = importlib.import_module("engine.data").read_dataset(config.dataset, config.buckets)
    adapter = importlib.import_module("engine.families").get(config.family)
    targets = adapter.lora_targets(adapter.load_denoiser(config.weights.denoiser.path))
    disk = importlib.import_module("backend.disk")
    footprint = dataclasses.replace(adapter.footprint, text_width=TEXT_DIM)
    return disk.estimate_run_bytes(config, items, targets, footprint).total


@pytest.mark.parametrize("keep_optimizer", [True, False])
def test_the_disk_estimate_covers_a_real_tiny_run_within_the_stated_factor(make_run, keep_optimizer):
    run_dir = make_run(
        training__max_steps=STEPS, checkpoints__every_steps=2, checkpoints__keep_optimizer=keep_optimizer,
        samples__every_steps=4,
    )
    assert run(run_dir) == 0

    written = written_bytes(run_dir)
    estimated = estimated_bytes(run_dir)

    assert written <= estimated <= written * FACTOR
