import asyncio
import importlib
from types import SimpleNamespace

import pytest
import torch
import yaml
from PIL import Image

from src.platform.version import POTIONUI_VERSION
from src.plugin_api import models
from src.plugin_api.media import save_user_media
from test_lora_trainer_dataset_media import plugin, world  # noqa: F401
from test_lora_trainer_moss_io import caption_encoder, int8_state, vae_file, write  # noqa: F401
from test_lora_trainer_support import PLUGIN_ROOT
from test_lora_trainer_tiny_run import events, finished, tiny_denoiser_state

SIDE = 64
IMAGE_COUNT = 10
STEPS = 2
OPTIONS = {"max_steps": STEPS, "checkpoint_every": STEPS, "sample_every": 0, "resolution": 512, "rank": 4, "alpha": 4.0}
TYPES = {"denoiser": "diffusion_model", "text_encoder": "text_encoder", "vae": "vae"}
SHAS = {role: letter * 64 for role, letter in zip(TYPES, "abc")}
FREE_MIB = 12000


def noise_image(path, seed):
    generator = torch.Generator().manual_seed(seed)
    pixels = torch.randint(0, 256, (SIDE, SIDE, 3), generator=generator, dtype=torch.uint8)
    Image.frombytes("RGB", (SIDE, SIDE), bytes(pixels.flatten().tolist())).save(path)
    return path


def distinct_vectors(paths):
    return [[1.0 if column == row else 0.0 for column in range(len(paths))] for row in range(len(paths))]


def one_face_each(paths, min_score):
    return [[{"x": 0, "y": 0, "width": 8, "height": 8, "score": 0.9}] for _ in paths]


@pytest.fixture
def catalogue(tmp_path, vae_file, monkeypatch):
    folder = tmp_path / "models"
    folder.mkdir()
    files = {
        "denoiser": write(folder / "dit-int8.safetensors", int8_state(tiny_denoiser_state())),
        "text_encoder": folder / "te.safetensors",
        "vae": vae_file,
    }
    files["text_encoder"].write_bytes(b"replaced by the small caption encoder")
    records = {f"{role}-model": (role, path) for role, path in files.items()}

    def resolve(model_id):
        if model_id not in records:
            raise models.ModelFileUnavailable(f"model '{model_id}' has no known location")
        return records[model_id][1]

    def for_path(path, admin=False):
        for model_id, (role, known) in records.items():
            if str(known) == str(path):
                return {"id": model_id, "filename": known.name, "model_type": TYPES[role], "sha256": SHAS[role], "is_directory": False}
        return None

    monkeypatch.setattr(models, "resolve_model_file", resolve)
    monkeypatch.setattr(models, "model_for_path", for_path)
    monkeypatch.setattr(models, "visible_model_ids", lambda user_id: sorted(records))
    monkeypatch.setattr(models, "model_for_sha256", lambda sha256, **options: None)
    return {role: f"{role}-model" for role in files}, files


@pytest.fixture
def server(world, plugin, catalogue, caption_encoder, monkeypatch):
    from src.plugin_api import media

    modules = SimpleNamespace(**{name: importlib.import_module(f"backend.{name}") for name in ("gpu_guard", "planning", "run_config", "runs", "settings")})
    defaults = {entry["name"]: entry.get("default") for entry in yaml.safe_load((PLUGIN_ROOT / "manifest.yml").read_text(encoding="utf-8"))["settings"]}
    monkeypatch.setattr(modules.settings, "get_setting", defaults.__getitem__)
    monkeypatch.setattr(modules.gpu_guard, "free_mib", lambda: FREE_MIB)
    monkeypatch.setattr(media, "embed_images", distinct_vectors)
    monkeypatch.setattr(media, "detect_faces", one_face_each)
    monkeypatch.setattr(importlib.import_module("engine.families.moss_image_io"), "load_text_encoder", lambda path: caption_encoder)
    return modules


def test_a_planned_run_writes_a_config_the_real_engine_trains_from_to_the_end(world, plugin, server, catalogue, tmp_path):
    chosen, files = catalogue
    world.work.mkdir(exist_ok=True)
    stored = [
        asyncio.run(save_user_media(world.owner, noise_image(world.work / f"photo-{number}.png", number)))
        for number in range(IMAGE_COUNT)
    ]
    dataset = plugin.datasets.create(world.owner, "Portraits", "character", "zxq", "woman")
    for item in plugin.dataset_items.add(world.owner, dataset["id"], [entry["ref"] for entry in stored])["added"]:
        plugin.dataset_items.set_caption(world.owner, item["id"], "looking at the camera")
    app = SimpleNamespace(version=POTIONUI_VERSION)

    run = server.planning.create(world.owner, app, dataset["id"], {"models": chosen, "options": OPTIONS})
    run_dir = plugin.paths.run_dir(plugin.paths.roots(), run["id"])
    server.run_config.write(run, run_dir)
    config = plugin.config.load_config(run_dir / server.run_config.CONFIG_FILE)

    assert run["state"] == server.runs.QUEUED
    assert config.run_id == run["id"]
    assert config.weights.denoiser.format == "int8_convrot"
    assert {role: getattr(config.weights, role).path for role in files} == {role: str(path) for role, path in files.items()}
    assert config.dataset.version_dir == str(plugin.paths.version_dir(plugin.paths.roots(), dataset["id"], run["dataset_version_id"]))
    assert importlib.import_module("engine.loop").main(run_dir) == 0
    assert (finished(run_dir)["status"], finished(run_dir)["step"]) == ("done", STEPS)
    assert not [event for event in events(run_dir) if event["type"] == "error"]
