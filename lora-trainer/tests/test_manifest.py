import importlib
import re

import pytest
from backend import PLUGIN_ID, PLUGIN_VERSION
from engine import CONFIG_SCHEMA, ENGINE_VERSION

from .conftest import MANIFEST, PLUGIN_ROOT

VERSION = re.compile(r"\d+\.\d+\.\d+")
HANDLERS = {
    "plugin.lifecycle.boot": "on_boot",
    "plugin.lifecycle.ready": "on_ready",
    "plugin.lifecycle.disable": "on_disable",
    "generation.before_start": "on_before_start",
}


def test_the_manifest_names_the_plugin_and_its_version():
    assert MANIFEST["id"] == PLUGIN_ID == "lora-trainer"
    assert MANIFEST["name"] == "LoRA Trainer"
    assert MANIFEST["version"] == PLUGIN_VERSION == "0.0.1"
    assert MANIFEST["author"] == "M4-S4"
    assert MANIFEST["license"] == "GPL-3.0"


def test_the_plugin_is_a_server_side_tool_with_no_page_yet():
    assert MANIFEST["type"] == "backend-only"
    assert MANIFEST["category"] == "tools"
    assert "pages" not in MANIFEST and "sidebar" not in MANIFEST


def test_the_manifest_points_at_the_module_that_holds_the_routes_of_the_plugin():
    module = MANIFEST["api"]["module"]

    assert (PLUGIN_ROOT / module).is_file()
    routes = importlib.import_module(module.removesuffix(".py").replace("/", ".")).router.routes
    assert routes and all(route.path.startswith(f"/api/plugins/{PLUGIN_ID}/") for route in routes)


@pytest.mark.parametrize("hook, function", HANDLERS.items())
def test_the_manifest_declares_each_handler_once(hook, function):
    handlers = [entry["handler"] for entry in MANIFEST["hooks"]["backend"] if entry["hook"] == hook]

    assert len(handlers) == 1
    module, name = handlers[0].rsplit(".", 1)
    assert name == function
    assert callable(getattr(importlib.import_module(module), name))


def test_every_setting_tells_the_administrator_what_it_does():
    assert MANIFEST["settings"]
    for entry in MANIFEST["settings"]:
        assert entry["label"].strip() and entry["description"].strip(), entry["name"]


def test_the_engine_states_its_version_and_the_schema_of_its_config():
    assert VERSION.fullmatch(ENGINE_VERSION)
    assert CONFIG_SCHEMA == 1
