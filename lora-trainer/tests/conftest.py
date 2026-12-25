import importlib
import sys
from functools import partial
from pathlib import Path
from types import SimpleNamespace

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


class StoredRows:
    def __init__(self, plugin_id, rows):
        self.plugin_id = plugin_id
        self.rows = rows

    def get_plugin_settings(self, plugin_id):
        if plugin_id != self.plugin_id:
            return []
        return [SimpleNamespace(setting_key=key, setting_value=value) for key, value in self.rows.items()]

    def get_plugin(self, plugin_id):
        return SimpleNamespace(settings=MANIFEST["settings"]) if plugin_id == self.plugin_id else None


def store_settings(monkeypatch, rows):
    from backend import PLUGIN_ID
    from src.plugin_api import storage

    instance = StoredRows(PLUGIN_ID, rows)
    monkeypatch.setattr(storage, "plugin_settings", partial(storage.plugin_settings, repository=instance, registry=instance))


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


from .dataset_support import library, trainers  # noqa: F401
from .weight_support import catalogue  # noqa: F401
