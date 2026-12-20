import asyncio
import importlib
import os

import pytest
from PIL import Image
from test_lora_trainer_dataset_media import plugin, upload, world  # noqa: F401
from test_lora_trainer_support import PLUGIN_ID

from src.features.prompt_enhancement.media import MAX_IMAGE_BYTES, encode_media, locate
from src.plugin_api import prompts
from src.plugin_api.media import save_user_media

BIG_SIDE = 1500


@pytest.fixture
def captioning(world, plugin, tmp_path, monkeypatch):  # noqa: F811
    storage = tmp_path / "library"
    plugin_storage = storage / "plugins" / PLUGIN_ID
    monkeypatch.setattr(plugin.paths, "storage_dir", lambda: storage)
    monkeypatch.setattr(plugin.paths, "_current", plugin.paths.Roots(datasets=plugin_storage / "datasets", runs=plugin_storage / "runs"))
    sent = []

    async def write(user_id, instruction, *, media=(), **options):
        files = [locate(str(storage), entry["value"]) for entry in media]
        sent.append({"values": [entry["value"] for entry in media], "sizes": [path.stat().st_size for path in files]})
        encoded = await encode_media(str(storage), media)
        return {"text": f"{len(encoded)} image seen", "reasoning": None, "model_id": None, "llm_id": "llm"}

    monkeypatch.setattr(prompts, "write_prompt_for_preset", write)
    return type("Captioning", (), {"module": importlib.import_module("backend.captions"), "sent": sent, "plugin_storage": plugin_storage})


def captioned(world, plugin, captioning, stored):  # noqa: F811
    dataset = plugin.datasets.create(world.owner, "Portraits", "character", "zxq", "woman")
    item = plugin.dataset_items.add(world.owner, dataset["id"], [stored["ref"]])["added"][0]
    return asyncio.run(captioning.module.caption_item(world.owner, dataset, item))


def test_a_library_image_is_shown_to_the_language_model_from_its_own_stored_file(world, plugin, captioning):  # noqa: F811
    stored = upload(world, world.owner, "photo.png", (200, 30, 30))

    text = captioned(world, plugin, captioning, stored)

    assert text == ["1 image seen"]
    assert captioning.sent[0]["values"] == [stored["value"]]


def test_a_library_image_over_the_limit_of_the_core_is_shown_as_a_reduced_copy_that_is_then_deleted(world, plugin, captioning):  # noqa: F811
    world.work.mkdir(exist_ok=True)
    path = world.work / "big.png"
    Image.frombytes("RGB", (BIG_SIDE, BIG_SIDE), os.urandom(BIG_SIDE * BIG_SIDE * 3)).save(path)
    assert path.stat().st_size > MAX_IMAGE_BYTES
    stored = asyncio.run(save_user_media(world.owner, path))

    text = captioned(world, plugin, captioning, stored)

    assert text == ["1 image seen"]
    assert captioning.sent[0]["values"][0].startswith(f"plugins/{PLUGIN_ID}/tmp/")
    assert captioning.sent[0]["sizes"][0] <= MAX_IMAGE_BYTES
    assert list((captioning.plugin_storage / "tmp").iterdir()) == []
