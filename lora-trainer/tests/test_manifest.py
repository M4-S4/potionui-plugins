import re

from backend import PLUGIN_ID, PLUGIN_VERSION
from engine import CONFIG_SCHEMA, ENGINE_VERSION

from .conftest import MANIFEST

VERSION = re.compile(r"\d+\.\d+\.\d+")


def test_the_manifest_names_the_plugin_and_its_version():
    assert MANIFEST["id"] == PLUGIN_ID == "lora-trainer"
    assert MANIFEST["name"] == "LoRA Trainer"
    assert MANIFEST["version"] == PLUGIN_VERSION == "0.0.1"
    assert MANIFEST["author"] == "M4-S4"
    assert MANIFEST["license"] == "GPL-3.0"


def test_the_plugin_adds_no_page_and_no_route_yet():
    assert MANIFEST["type"] == "backend-only"
    assert MANIFEST["category"] == "tools"
    assert "pages" not in MANIFEST and "api" not in MANIFEST


def test_the_engine_states_its_version_and_the_schema_of_its_config():
    assert VERSION.fullmatch(ENGINE_VERSION)
    assert CONFIG_SCHEMA == 1
