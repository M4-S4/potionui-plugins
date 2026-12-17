import importlib
import sys
from pathlib import Path

import pytest
import yaml

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("backend", "engine", "hooks")

for _key in list(sys.modules):
    if _key.split(".", 1)[0] in PACKAGES:
        del sys.modules[_key]

if str(PLUGIN_ROOT) in sys.path:
    sys.path.remove(str(PLUGIN_ROOT))
sys.path.insert(0, str(PLUGIN_ROOT))

importlib.invalidate_caches()

MANIFEST = yaml.safe_load((PLUGIN_ROOT / "manifest.yml").read_text(encoding="utf-8"))

ULID = "01M4NGDDGASNZ1SFY7236C95QW"
OTHER_ULID = "01M4NGDDGASNZ1SFY7236C95QX"


@pytest.fixture
def roots(tmp_path, monkeypatch):
    from backend import PLUGIN_ID, paths

    plugin_storage = tmp_path / "storage" / "plugins" / PLUGIN_ID
    current = paths.Roots(datasets=plugin_storage / "datasets", runs=plugin_storage / "runs")
    monkeypatch.setattr(paths, "_current", current)
    return current


@pytest.fixture
def plugin_db(tmp_path):
    from src.plugin_api import scratch_database, use_database

    database = scratch_database(tmp_path / "test.sqlite", core_schema=False)
    with use_database(database):
        yield database
