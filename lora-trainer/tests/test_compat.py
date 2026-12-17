import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from backend import PLUGIN_ID, compat

from .conftest import PLUGIN_ROOT

VALIDATED = "0.4.0"
UNVALIDATED = "9.9.9"
FAMILY = "moss_image"
SWITCH_WORD = "administrator"


def stored(monkeypatch, rows):
    import src.plugin_api

    monkeypatch.setattr(
        src.plugin_api, "PluginRepository",
        lambda: SimpleNamespace(
            get_plugin_setting=lambda plugin_id, key: SimpleNamespace(setting_value=rows[key]) if plugin_id == PLUGIN_ID and key in rows else None
        ),
    )


def test_a_validated_core_version_makes_training_available():
    status = compat.training_availability(VALIDATED, forced=False)

    assert status.available is True
    assert status.reason == ""
    assert status.core_version == VALIDATED
    assert FAMILY in status.families


def test_an_unvalidated_core_version_blocks_training_with_the_reason():
    status = compat.training_availability(UNVALIDATED, forced=False)

    assert status.available is False
    assert status.families == ()
    assert UNVALIDATED in status.reason
    assert VALIDATED in status.reason
    assert SWITCH_WORD in status.reason


def test_an_unreadable_core_version_blocks_training_with_the_reason():
    status = compat.training_availability(None, forced=False)

    assert status.available is False
    assert status.core_version is None
    assert "version" in status.reason
    assert SWITCH_WORD in status.reason


@pytest.mark.parametrize("version", [UNVALIDATED, None])
def test_the_admin_switch_opens_training_on_any_core_version(version):
    status = compat.training_availability(version, forced=True)

    assert status.available is True
    assert status.reason == ""
    assert FAMILY in status.families


@pytest.mark.parametrize(
    "app, expected",
    [
        (SimpleNamespace(version=VALIDATED), VALIDATED),
        (SimpleNamespace(version=f" {VALIDATED} "), VALIDATED),
        (SimpleNamespace(version=""), None),
        (SimpleNamespace(version=4), None),
        (SimpleNamespace(), None),
    ],
)
def test_the_core_version_is_read_from_the_application(app, expected):
    assert compat.core_version(app) == expected


def test_the_core_version_reaches_a_plugin_route_through_its_request():
    from fastapi import APIRouter, FastAPI, Request
    from fastapi.testclient import TestClient

    router = APIRouter()

    @router.get("/version")
    def read(request: Request):
        return {"version": compat.core_version(request.app)}

    app = FastAPI(version=VALIDATED)
    app.include_router(router)

    assert TestClient(app).get("/version").json() == {"version": VALIDATED}


@pytest.mark.parametrize(
    "version, rows, available",
    [
        (VALIDATED, {}, True),
        (UNVALIDATED, {}, False),
        (UNVALIDATED, {"force_unvalidated_core": "false"}, False),
        (UNVALIDATED, {"force_unvalidated_core": "true"}, True),
    ],
)
def test_the_training_status_of_an_application_follows_the_admin_switch(monkeypatch, version, rows, available):
    stored(monkeypatch, rows)

    assert compat.training_status(SimpleNamespace(version=version)).available is available


def test_the_engine_adapters_read_the_same_validated_versions():
    from engine.families import FAMILIES, get

    assert {family: get(family).validated_core_versions for family in FAMILIES} == compat.VALIDATED_CORE_VERSIONS


def test_the_compatibility_check_loads_neither_torch_nor_the_engine_families(tmp_path):
    code = "import sys; import backend.compat; print(sorted(name for name in ('torch', 'engine.families') if name in sys.modules))"
    environment = {**os.environ, "PYTHONPATH": str(PLUGIN_ROOT)}
    done = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env=environment, capture_output=True, text=True, timeout=120)

    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.strip().splitlines()[-1] == "[]"


def test_the_compatibility_check_loads_as_part_of_the_plugin_package_without_the_plugin_folder_on_the_import_path(tmp_path):
    code = (
        "import importlib, sys, types\n"
        "package = types.ModuleType('lora_trainer')\n"
        "package.__path__ = [sys.argv[1]]\n"
        "sys.modules['lora_trainer'] = package\n"
        "compat = importlib.import_module('lora_trainer.backend.compat')\n"
        f"print(compat.training_availability({VALIDATED!r}, False).available, 'engine' in sys.modules)"
    )
    environment = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    done = subprocess.run([sys.executable, "-c", code, str(PLUGIN_ROOT)], cwd=tmp_path, env=environment, capture_output=True, text=True, timeout=120)

    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.strip().splitlines()[-1] == "True False"
