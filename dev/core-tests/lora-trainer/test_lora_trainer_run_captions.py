import importlib
import json

import torch

from test_lora_trainer_moss_io import caption_encoder, vae_file  # noqa: F401
from test_lora_trainer_support import engine  # noqa: F401
from test_lora_trainer_tiny_run import dataset_dir, denoiser_128, lora_weights, make_run, run  # noqa: F401

STEPS = 12
VARIANTS = ["picture number 0 seen again", "picture number 0 told otherwise"]
PREFIX = "zxq woman, "


def with_variants(run_dir, variants):
    path = dataset_dir(run_dir) / "captions.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["items"][0]["variants"] = variants
    path.write_text(json.dumps(document), encoding="utf-8")
    return run_dir


def recorded_texts(monkeypatch):
    conditions = importlib.import_module("engine.conditions").Conditions
    batch = conditions.batch
    seen = []

    def recording(self, texts, dtype):
        seen.extend(texts)
        return batch(self, texts, dtype)

    monkeypatch.setattr(conditions, "batch", recording)
    return seen


def test_every_caption_of_an_image_with_variants_is_trained_on_and_the_other_images_keep_their_one_caption(make_run, monkeypatch):
    seen = recorded_texts(monkeypatch)
    run_dir = with_variants(make_run(training__max_steps=STEPS, dataset__caption_dropout=0.0), VARIANTS)
    assert run(run_dir) == 0
    first = {PREFIX + text for text in ["picture number 0", *VARIANTS]}
    assert first <= set(seen)
    assert set(seen) - first == {f"{PREFIX}picture number {index}" for index in (1, 2, 3)}


def test_a_dataset_without_variants_draws_no_caption_so_its_run_matches_one_that_always_takes_the_main_caption(make_run, monkeypatch):
    plain = make_run("plain", training__max_steps=4)
    assert run(plain) == 0
    training = importlib.import_module("engine.training")
    monkeypatch.setattr(training.Trainer, "caption_of", lambda self, item: item.caption)
    fixed = make_run("fixed", training__max_steps=4)
    assert run(fixed) == 0
    expected, found = lora_weights(plain, 4), lora_weights(fixed, 4)
    assert all(torch.equal(found[name], expected[name]) for name in expected)
