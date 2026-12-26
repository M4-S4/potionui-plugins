import asyncio
import importlib
import shutil
import sys
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.features.generation.queue import GenerationQueue, QueuedGeneration
from src.features.llm.tools.registry import ToolRegistry
from src.features.models.attributes.seeding import BUILTIN_DEFINITIONS
from src.features.plugins.records import Plugin
from src.features.plugins.repository import PluginRepository
from src.platform.filesystem.model_roots import NoWriteRootError, RootReadOnlyError, RootUnavailableError
from src.platform.plugins import runtime_registries
from src.platform.plugins.hooks import HOOK_BLOCKING_WAITS_KEY, await_hook_blocking_waits
from src.platform.plugins.registry import PluginRegistry, PluginState
from src.platform.plugins.router_mounter import PluginRouterMounter
from src.platform.runtime.model_lifecycle.lifecycle import ModelLifecycle
from src.platform.version import POTIONUI_VERSION
from src.plugin_api import AccountType, HookContext, User, backends, get_current_active_user, models, plugin_settings, presets
from src.plugin_api.testing import scratch_database, use_database
from test_lora_trainer_support import PLUGIN_ID, PLUGIN_ROOT

PACKAGE = PLUGIN_ID.replace("-", "_")
STATUS_URL = f"/api/plugins/{PLUGIN_ID}/status"
RUNS_URL = f"/api/plugins/{PLUGIN_ID}/runs"
BASE_MODELS_URL = f"/api/plugins/{PLUGIN_ID}/base-models"
FAMILY = "moss_image"
SOCKET_PATH = f"/ws/plugins/{PLUGIN_ID}"
BEFORE_START = "generation.before_start"
LOCAL_BACKEND = {"id": "native-1", "execution_device": "this_host_gpu", "vram_free_gb": 11.0, "vram_total_gb": 12.0}
MEASURED_RUN = {"config": {"memory_preset": {"measured": {"driver_peak_mib": 9854, "idle_mib": 740}}}}
UNVALIDATED = "9.9.9"
TABLES = {
    "lora_trainer_datasets",
    "lora_trainer_dataset_items",
    "lora_trainer_dataset_versions",
    "lora_trainer_runs",
    "lora_trainer_checkpoints",
    "lora_trainer_run_spans",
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
        tools = ToolRegistry()
        registry = PluginRegistry(str(marketplace), str(local), router_mounter=mounter, tool_registry=tools)
        monkeypatch.setattr(runtime_registries, "_global_plugin_registry", registry)
        manifest = registry.get_plugin(PLUGIN_ID)
        PluginRepository().create_plugin(Plugin(
            id=PLUGIN_ID, name=manifest.name, version=manifest.version, type=manifest.plugin_type,
            enabled=True, manifest_path=str(local / PLUGIN_ID / "manifest.yml"),
        ))
        enabled = registry.enable_plugin(PLUGIN_ID)
        registry.run_boot_hook(PLUGIN_ID)
        try:
            yield SimpleNamespace(app=app, registry=registry, enabled=enabled, database=database, storage=tmp_path / "storage", tools=tools)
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


def test_the_core_registers_the_tools_of_the_plugin_for_the_assistant_and_mcp_and_drops_them_on_disable(server):
    names = ("lora_trainer_datasets", "lora_trainer_runs", "lora_trainer_run", "lora_trainer_plan", "lora_trainer_start")
    found = [server.tools.get(name) for name in names]

    assert all(tool is not None and tool.mcp for tool in found)
    assert [tool.read_only for tool in found] == [True, True, True, True, False]
    assert found[-1].approval_required({"launch_token": "t"})
    server.registry.disable_plugin(PLUGIN_ID)
    assert [server.tools.get(name) for name in names] == [None] * len(names)


def test_the_core_registers_the_limit_kinds_of_the_plugin_for_plans_measures_them_and_drops_them_on_disable(server):
    from src.platform.plugins.limit_kinds import MeasureContext

    keys = ("lora-trainer.disk", "lora-trainer.training_hours")
    found = [server.registry.limit_kind_registry.get(key) for key in keys]

    assert [(kind.value_type, kind.window, kind.source) for kind in found] == [("bytes", "none", PLUGIN_ID), ("count", "month", PLUGIN_ID)]
    assert not any(kind.applies_to(SimpleNamespace(point="submit")) for kind in found)
    context = MeasureContext(user_id="nobody", kind=keys[1], window_start=None, window_end=None, events=None)
    assert [kind.measure(context) for kind in found] == [0.0, 0.0]
    server.registry.disable_plugin(PLUGIN_ID)
    assert [server.registry.limit_kind_registry.get(key) for key in keys] == [None, None]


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
    assert listed.json()["data"] == [{**created.json()["data"], "cover": None, "images": 0}]
    assert {key: listed.json()["data"][0][key] for key in fields} == fields


def test_the_mounted_routes_list_no_run_for_a_signed_in_user_and_the_socket_is_mounted(server):
    with TestClient(server.app) as client:
        response = client.get(RUNS_URL)

    assert response.status_code == 200, response.text
    assert response.json() == {"success": True, "data": []}
    assert SOCKET_PATH in {getattr(route, "path", None) for route in server.app.router.routes}


def test_the_mounted_route_answers_for_the_family_the_engine_the_core_loaded_knows(server, monkeypatch):
    monkeypatch.setattr(backends, "list_backends", lambda: [LOCAL_BACKEND])
    monkeypatch.setattr(presets, "preset_template", lambda preset_id: None)
    monkeypatch.setattr(models, "model_for_sha256", lambda sha256, **options: None)
    with TestClient(server.app) as client:
        response = client.post(BASE_MODELS_URL, json={"model_ids": []})

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert (data["family"], data["models"], data["free_vram_mib"]) == (FAMILY, [], 11 * 1024)


def test_the_engine_the_core_loaded_raises_the_errors_the_backend_of_the_plugin_catches(server):
    families = importlib.import_module(f"{PACKAGE}.engine.families")
    errors = importlib.import_module(f"{PACKAGE}.engine.errors")

    assert families.get(FAMILY).family == FAMILY
    with pytest.raises(errors.EngineError):
        families.get("unknown")


def test_the_core_calls_the_plugin_before_a_local_generation_and_waits_for_the_card_it_asked_for(server, monkeypatch):
    monkeypatch.setattr(backends, "list_backends", lambda: [LOCAL_BACKEND])
    context = HookContext(
        hook_name=BEFORE_START, plugin_id="system",
        data={"generation_id": "generation-1", "backend_id": LOCAL_BACKEND["id"], "form_data": {}},
    )
    guard = sys.modules[f"{PACKAGE}.backend.gpu_guard"]
    seen = {}

    async def submitted():
        handled, success = server.registry.execute_hook(BEFORE_START, context)
        seen["left"] = len(handled.data.get(HOOK_BLOCKING_WAITS_KEY, []))
        await await_hook_blocking_waits(handled)
        return handled, success

    handled, success = asyncio.run(submitted())

    assert success is True
    assert seen["left"] == 1 and HOOK_BLOCKING_WAITS_KEY not in handled.data
    assert guard.HOLDS == 0 and guard.LAST_BUSY is not None


def test_the_core_drops_every_loaded_model_before_the_plugin_reads_the_free_memory_of_the_card(server, monkeypatch):
    lifecycle = ModelLifecycle(gpu_monitor=None, settings=None)
    lifecycle.acquire("denoiser", "fingerprint", object)
    loaded = lifecycle.stats()["entries"]
    monkeypatch.setattr(runtime_registries, "_container", SimpleNamespace(model_lifecycle=lifecycle))
    monkeypatch.setattr(backends, "list_backends", lambda: [LOCAL_BACKEND])
    guard = sys.modules[f"{PACKAGE}.backend.gpu_guard"]

    refusal = guard.admit(MEASURED_RUN)

    assert (loaded, lifecycle.stats()["entries"], refusal) == (1, 0, None)


def test_the_plugin_sees_the_card_taken_while_the_generation_queue_of_the_core_holds_a_generation(server, monkeypatch):
    guard = sys.modules[f"{PACKAGE}.backend.gpu_guard"]
    now = datetime.now(UTC)
    seen = []

    async def dispatch(item):
        return None

    async def generating():
        queue = GenerationQueue(dispatch=dispatch)
        monkeypatch.setattr(runtime_registries, "_container", SimpleNamespace(
            generation_orchestrator=SimpleNamespace(queue=queue),
            model_lifecycle=ModelLifecycle(gpu_monitor=None, settings=None),
        ))
        seen.append(guard.clear(now))
        await queue.enqueue(QueuedGeneration(generation_id="generation-1", backend_id=LOCAL_BACKEND["id"]))
        seen.append(guard.clear(now + timedelta(seconds=1)))
        await queue.release(LOCAL_BACKEND["id"], "generation-1")
        seen.append(guard.clear(now + timedelta(seconds=2)))
        seen.append(guard.clear(now + timedelta(seconds=1 + plugin_settings(PLUGIN_ID)["resume_delay_s"])))

    asyncio.run(generating())

    assert seen == [True, False, False, True]


def test_the_plugin_sees_the_card_taken_while_another_feature_of_the_core_leases_a_model(server, monkeypatch):
    guard = sys.modules[f"{PACKAGE}.backend.gpu_guard"]
    lifecycle = ModelLifecycle(gpu_monitor=None, settings=None)

    async def dispatch(item):
        return None

    async def leasing():
        monkeypatch.setattr(runtime_registries, "_container", SimpleNamespace(
            generation_orchestrator=SimpleNamespace(queue=GenerationQueue(dispatch=dispatch)), model_lifecycle=lifecycle,
        ))
        lifecycle.begin_lease("caption-1")
        during = guard.clear(datetime.now(UTC))
        lifecycle.end_lease("caption-1")
        return during, guard.clear(datetime.now(UTC) + timedelta(hours=1))

    assert asyncio.run(leasing()) == (False, True)


@pytest.mark.parametrize("error, said", [
    (RootReadOnlyError("nas"), "Root 'nas' is read-only"),
    (RootUnavailableError("nas", "offline"), "Root 'nas' is offline"),
    (NoWriteRootError("lora"), "No write root is configured for model type 'lora'"),
])
def test_the_plugin_refuses_an_export_with_what_the_core_says_of_its_model_root(server, monkeypatch, error, said):
    exporting = sys.modules[f"{PACKAGE}.backend.export"]
    refusals = sys.modules[f"{PACKAGE}.backend.errors"]

    def unusable(model_type):
        raise error

    monkeypatch.setattr(models, "model_write_dir", unusable)

    with pytest.raises(refusals.Invalid) as refused:
        exporting._folder()

    assert refused.value.code == "model_folder_not_writable" and said in refused.value.message


def test_the_core_stores_trigger_words_as_a_list_under_the_key_the_plugin_writes(server):
    triggers = [definition for definition in BUILTIN_DEFINITIONS if definition.key == models.WellKnownModelMetadataField.TRIGGERS]

    assert [(definition.key, definition.field_type) for definition in triggers] == [("triggers", "tags")]


def test_the_result_and_cleanup_routes_are_mounted_and_answer_for_an_unknown_run(server):
    unknown = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
    with TestClient(server.app) as client:
        answers = [client.get(f"{RUNS_URL}/{unknown}/{leaf}") for leaf in ("result", "purge")]

    assert [(answer.status_code, answer.json()["detail"]["error"]) for answer in answers] == [(404, "run_not_found")] * 2
