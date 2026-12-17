import logging

from backend import PLUGIN_ID, paths, tables
from hooks import lifecycle_hooks
from src.plugin_api import HookContext

from .test_tables import _table_names


def _context():
    return HookContext(hook_name="plugin.lifecycle.boot", plugin_id=PLUGIN_ID, data={"plugin_id": PLUGIN_ID})


def _broken():
    raise OSError("read-only file system")


def test_on_boot_creates_the_folders_and_the_tables(roots, plugin_db):
    context = _context()

    assert lifecycle_hooks.on_boot(context) is context
    assert roots.datasets.is_dir()
    assert roots.runs.is_dir()
    assert _table_names(plugin_db) == set(tables.TABLE_NAMES)


def test_a_second_boot_keeps_everything_in_place(roots, plugin_db):
    lifecycle_hooks.on_boot(_context())
    (roots.runs / "kept").mkdir()

    lifecycle_hooks.on_boot(_context())

    assert (roots.runs / "kept").is_dir()
    assert _table_names(plugin_db) == set(tables.TABLE_NAMES)


def test_a_folder_failure_is_logged_and_the_tables_are_still_created(monkeypatch, plugin_db, caplog):
    monkeypatch.setattr(paths, "roots", _broken)
    context = _context()

    with caplog.at_level(logging.ERROR):
        assert lifecycle_hooks.on_boot(context) is context

    assert [record.exc_info[0] for record in caplog.records] == [OSError]
    assert _table_names(plugin_db) == set(tables.TABLE_NAMES)


def test_a_table_failure_is_logged_and_the_folders_are_still_created(monkeypatch, roots, caplog):
    monkeypatch.setattr(tables, "create_tables", _broken)
    context = _context()

    with caplog.at_level(logging.ERROR):
        assert lifecycle_hooks.on_boot(context) is context

    assert [record.exc_info[0] for record in caplog.records] == [OSError]
    assert roots.datasets.is_dir()
    assert roots.runs.is_dir()
