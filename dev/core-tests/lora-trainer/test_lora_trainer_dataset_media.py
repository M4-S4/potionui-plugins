import asyncio
import importlib
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image
from test_lora_trainer_support import PLUGIN_ROOT, forget_plugin_modules

from src.features.media.file_resolver import FilePathResolver
from src.features.media.image_processor import ImageProcessor
from src.features.media.media_types import MediaTypeResolver
from src.features.media.store import MediaStore
from src.features.media.upload_repository import UploadRepository
from src.platform.filesystem.storage_driver import LocalFileStorageDriver
from src.platform.plugins import PluginRegistry, runtime_registries
from src.platform.settings.settings import Settings
from src.plugin_api import AccountType, User
from src.plugin_api.media import save_user_media
from src.plugin_api.testing import scratch_database, use_database
from tests.fixtures.seed import seed_user

OWNER, OTHER = "owner", "other"
COLORS = [(200, 30, 30), (30, 200, 30)]
TINY_AREA, TINY_STEP = 128, 2


def user(user_id, account_type):
    return User(id=user_id, username=user_id, email=f"{user_id}@example.test", password_hash="hash", account_type=account_type)


def unblocked(hook, initial_data=None):
    return SimpleNamespace(data={**(initial_data or {}), "blocked": False}), []


@pytest.fixture
def plugin():
    path = list(sys.path)
    forget_plugin_modules()
    sys.path.insert(0, str(PLUGIN_ROOT))
    importlib.invalidate_caches()
    try:
        yield SimpleNamespace(**{name: importlib.import_module(f"backend.{name}") for name in ("paths", "tables", "datasets", "dataset_items", "dataset_versions")},
                              config=importlib.import_module("engine.config"), data=importlib.import_module("engine.data"))
    finally:
        forget_plugin_modules()
        sys.path[:] = path


@pytest.fixture
def world(tmp_path, monkeypatch, plugin):
    database = scratch_database(tmp_path / "db.sqlite")
    with use_database(database):
        for user_id in (OWNER, OTHER):
            seed_user(database, user_id)
        hooks = Mock(spec=PluginRegistry)
        hooks.execute_hook.side_effect = unblocked
        store = MediaStore(
            file_resolver=Mock(spec=FilePathResolver),
            image_processor=ImageProcessor(),
            media_type_resolver=MediaTypeResolver(),
            file_repository=Mock(),
            generation_repository=Mock(),
            settings=Mock(spec=Settings),
            file_service=Mock(),
            plugin_registry=hooks,
            upload_repository=UploadRepository(),
            storage_driver=LocalFileStorageDriver(str(tmp_path / "library")),
        )
        monkeypatch.setattr(runtime_registries, "_container", SimpleNamespace(media_store=store, model_roots=SimpleNamespace(type_dirs=lambda kind: [])))
        storage = tmp_path / "plugin-storage"
        monkeypatch.setattr(plugin.paths, "_current", plugin.paths.Roots(datasets=storage / "datasets", runs=storage / "runs"))
        plugin.tables.create_tables()
        yield SimpleNamespace(store=store, work=tmp_path / "work", owner=user(OWNER, AccountType.ADMIN), other=user(OTHER, AccountType.USER))


def upload(world, owner, name, color):
    world.work.mkdir(exist_ok=True)
    path = world.work / name
    Image.new("RGB", (16, 16), color).save(path)
    return asyncio.run(save_user_media(owner, path))


def test_library_uploads_are_added_then_frozen_through_the_real_media_functions(world, plugin):
    stored = [upload(world, world.owner, f"photo-{number}.png", color) for number, color in enumerate(COLORS)]
    dataset = plugin.datasets.create(world.owner, "Portraits", "character", "zxq", "woman")
    items = plugin.dataset_items.add(world.owner, dataset["id"], [entry["ref"] for entry in stored])["added"]
    for item in items:
        plugin.dataset_items.set_caption(world.owner, item["id"], "smiling")

    version = plugin.dataset_versions.freeze(world.owner, dataset["id"])

    folder = plugin.paths.version_dir(plugin.paths.roots(), dataset["id"], version["id"])
    assert [(folder / name).read_bytes() for name in ("0001.png", "0002.png")] == [
        world.store.storage_driver.get_bytes(entry["value"]) for entry in stored
    ]
    buckets = plugin.config.Buckets(area=TINY_AREA, step=TINY_STEP, upscale=False)
    engine_dataset = plugin.config.Dataset(version_dir=str(folder), trigger="zxq", class_word="woman", caption_dropout=0.0, flip=False)
    before = plugin.data.read_dataset(engine_dataset, buckets)
    assert [entry.caption for entry in before] == ["zxq woman, smiling"] * 2

    for entry in stored:
        world.store.delete_upload(entry["value"].rsplit("/", 1)[-1], OWNER)

    assert plugin.data.read_dataset(engine_dataset, buckets) == before
    with pytest.raises(plugin.dataset_versions.Invalid) as refused:
        plugin.dataset_versions.freeze(world.owner, dataset["id"])
    assert (refused.value.code, refused.value.items) == ("media_unavailable", tuple(item["id"] for item in items))


def test_the_real_core_refuses_another_users_upload(world, plugin):
    theirs = upload(world, world.other, "theirs.png", COLORS[0])
    dataset = plugin.datasets.create(world.owner, "Portraits", "character", "zxq", "woman")

    with pytest.raises(plugin.dataset_items.Invalid) as refused:
        plugin.dataset_items.add(world.owner, dataset["id"], [theirs["ref"]])

    assert refused.value.code == "not_found"
    assert plugin.dataset_items.list_for(world.owner, dataset["id"]) == []
