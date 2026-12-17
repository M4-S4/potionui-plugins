import shutil
import sys
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.features.plugins.records import Plugin
from src.features.plugins.repository import PluginRepository
from src.platform.plugins import runtime_registries
from src.platform.plugins.registry import PluginRegistry, PluginState
from src.platform.plugins.router_mounter import PluginRouterMounter
from src.platform.version import POTIONUI_VERSION
from src.plugin_api import AccountType, User, get_current_active_user, plugin_settings
from src.plugin_api.testing import scratch_database, use_database
from test_lora_trainer_support import PLUGIN_ID, PLUGIN_ROOT

PACKAGE = PLUGIN_ID.replace("-", "_")
STATUS_URL = f"/api/plugins/{PLUGIN_ID}/status"
RUNS_URL = f"/api/plugins/{PLUGIN_ID}/runs"
SOCKET_PATH = f"/ws/plugins/{PLUGIN_ID}"
UNVALIDATED = "9.9.9"
TABLES = {
    "lora_trainer_datasets",
    "lora_trainer_dataset_items",
    "lora_trainer_dataset_versions",
    "lora_trainer_runs",
    "lora_trainer_checkpoints",
}
DEFAULTS = {
    "allowed_group": None,
    "gpu_policy": "generation_first",
    "max_run_hours": 24,
    "resume_delay_s": 30,
    "disk_quota_gb": 100,
    "force_unvalidated_core": False,
}


def forget_loaded_plugin():
    for name in list(sys.modules):
        if name.split(".", 1)[0] == PACKAGE:
            del sys.modules[name]


@pytest.fixture
def server(tmp_path, monkeypatch):
    path = list(sys.path)
    forget_loaded_plugin()
    monkeypatch.chdir(tmp_path)
    database = scratch_database(tmp_path / "db.sqlite")
    with use_database(database):
        marketplace, local = tmp_path / "marketplace", tmp_path / "local"
        marketplace.mkdir()
        shutil.copytree(PLUGIN_ROOT, local / PLUGIN_ID, ignore=shutil.ignore_patterns("tests", "__pycache__"))
        app = FastAPI(version=POTIONUI_VERSION)
        app.dependency_overrides[get_current_active_user] = lambda: User(
            id="admin-1", username="admin", email="admin@test.com", password_hash="hash", account_type=AccountType.ADMIN,
        )
        mounter = PluginRouterMounter()
        mounter.attach(app)
        registry = PluginRegistry(str(marketplace), str(local), router_mounter=mounter)
        monkeypatch.setattr(runtime_registries, "_global_plugin_registry", registry)
        manifest = registry.get_plugin(PLUGIN_ID)
        PluginRepository().create_plugin(Plugin(
            id=PLUGIN_ID, name=manifest.name, version=manifest.version, type=manifest.plugin_type,
            enabled=True, manifest_path=str(local / PLUGIN_ID / "manifest.yml"),
        ))
        enabled = registry.enable_plugin(PLUGIN_ID)
        registry.run_boot_hook(PLUGIN_ID)
        try:
            yield SimpleNamespace(app=app, registry=registry, enabled=enabled, database=database, storage=tmp_path / "storage")
        finally:
            registry.disable_plugin(PLUGIN_ID)
            forget_loaded_plugin()
            sys.path[:] = path


def status(server):
    with TestClient(server.app) as client:
        response = client.get(STATUS_URL)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_the_core_enables_the_plugin_from_its_manifest_without_an_error(server):
    assert server.enabled is True
    assert server.registry.get_plugin_state(PLUGIN_ID) == PluginState.ENABLED
    assert server.registry.get_plugin_error(PLUGIN_ID) is None


def test_the_boot_of_the_plugin_creates_its_tables_and_its_storage_folders(server):
    with server.database.get_cursor() as cursor:
        cursor.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name LIKE 'lora_trainer_%'")
        tables = {row["name"] for row in cursor.fetchall()}

    assert tables == TABLES
    assert (server.storage / "plugins" / PLUGIN_ID / "datasets").is_dir()
    assert (server.storage / "plugins" / PLUGIN_ID / "runs").is_dir()


def test_the_core_reads_every_setting_of_the_manifest_with_its_default(server):
    assert plugin_settings(PLUGIN_ID) == DEFAULTS


def test_the_route_the_core_mounted_opens_training_on_the_core_these_tests_run_on(server):
    data = status(server)

    assert data["plugin"] == PLUGIN_ID
    assert data["core_version"] == POTIONUI_VERSION
    assert data["can_train"] is True
    assert data["training"]["available"] is True


def test_the_stored_administrator_switch_opens_training_on_a_core_version_that_was_not_validated(server):
    server.app.version = UNVALIDATED
    assert status(server)["training"]["available"] is False

    PluginRepository().set_plugin_setting(PLUGIN_ID, "force_unvalidated_core", "true")

    assert status(server)["training"]["available"] is True


def test_a_dataset_is_created_and_listed_through_the_mounted_routes_on_the_tables_the_boot_created(server):
    fields = {"name": "Portraits", "recipe": "character", "trigger_word": "zxq", "class_word": "woman"}
    with TestClient(server.app) as client:
        created = client.post(f"/api/plugins/{PLUGIN_ID}/datasets", json=fields)
        listed = client.get(f"/api/plugins/{PLUGIN_ID}/datasets")

    assert created.status_code == 200, created.text
    assert listed.json()["data"] == [created.json()["data"]]
    assert {key: listed.json()["data"][0][key] for key in fields} == fields


def test_the_mounted_routes_list_no_run_for_a_signed_in_user_and_the_socket_is_mounted(server):
    with TestClient(server.app) as client:
        response = client.get(RUNS_URL)

    assert response.status_code == 200, response.text
    assert response.json() == {"success": True, "data": []}
    assert SOCKET_PATH in {getattr(route, "path", None) for route in server.app.router.routes}
