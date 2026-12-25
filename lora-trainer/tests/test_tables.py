import sqlite3

import pytest

from backend import tables

from .conftest import ULID

EXPECTED_COLUMNS = {
    "lora_trainer_datasets": [
        "id", "owner_user_id", "name", "recipe", "trigger_word", "class_word", "created_at", "updated_at",
    ],
    "lora_trainer_dataset_items": [
        "id", "dataset_id", "media_ref", "caption", "state", "preflight", "created_at", "updated_at", "variants", "styled_captions",
        "captioned_for",
    ],
    "lora_trainer_dataset_versions": ["id", "dataset_id", "fingerprint", "created_at"],
    "lora_trainer_runs": [
        "id", "owner_user_id", "dataset_version_id", "base_model_id", "base_model_sha256", "config", "state", "step",
        "error_code", "error_message", "chosen_checkpoint_id", "output_model_id", "intent", "interrupted_by", "queued_at",
        "events_offset", "created_at", "updated_at", "started_at", "finished_at", "load_test_generation_id", "start_after",
        "idle_minutes", "finished_step",
    ],
    "lora_trainer_checkpoints": ["id", "run_id", "step", "path", "samples", "identity_score", "created_at"],
    "lora_trainer_run_spans": ["id", "run_id", "owner_user_id", "started_at", "ended_at"],
}


def _table_names(db):
    with db.get_cursor() as cursor:
        cursor.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")
        return {row["name"] for row in cursor.fetchall()}


def _columns(db, table):
    with db.get_cursor() as cursor:
        cursor.execute(f"PRAGMA table_info({table})")
        return [row["name"] for row in cursor.fetchall()]


def _primary_keys(db, table):
    with db.get_cursor() as cursor:
        cursor.execute(f"PRAGMA table_info({table})")
        return [(row["name"], row["type"]) for row in cursor.fetchall() if row["pk"]]


def _schema(db):
    with db.get_cursor() as cursor:
        cursor.execute("SELECT type, name, tbl_name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY name")
        return [tuple(row) for row in cursor.fetchall()]


def test_table_names_are_the_six_prefixed_plugin_tables():
    assert set(tables.TABLE_NAMES) == set(EXPECTED_COLUMNS)


def test_create_tables_creates_exactly_the_plugin_tables(plugin_db):
    tables.create_tables()

    assert _table_names(plugin_db) == set(EXPECTED_COLUMNS)


def test_tables_have_the_planned_columns(plugin_db):
    tables.create_tables()

    assert {table: _columns(plugin_db, table) for table in EXPECTED_COLUMNS} == EXPECTED_COLUMNS


def test_every_table_is_keyed_by_a_text_id(plugin_db):
    tables.create_tables()

    assert all(_primary_keys(plugin_db, table) == [("id", "TEXT")] for table in EXPECTED_COLUMNS)


def test_a_second_create_tables_runs_without_error_and_changes_nothing(plugin_db):
    tables.create_tables()
    schema = _schema(plugin_db)

    tables.create_tables()

    assert _schema(plugin_db) == schema


def test_create_tables_keeps_the_rows_already_stored(plugin_db):
    tables.create_tables()
    with plugin_db.get_cursor() as cursor:
        cursor.execute(
            "INSERT INTO lora_trainer_datasets (id, owner_user_id, name, recipe) VALUES (?, 'user-1', 'Portraits', 'character')",
            (ULID,),
        )

    tables.create_tables()

    with plugin_db.get_cursor() as cursor:
        cursor.execute("SELECT id, name FROM lora_trainer_datasets")
        assert [tuple(row) for row in cursor.fetchall()] == [(ULID, "Portraits")]


def test_a_new_dataset_item_is_active_and_a_new_run_is_queued_at_step_zero_with_no_event_read(plugin_db):
    tables.create_tables()
    with plugin_db.get_cursor() as cursor:
        cursor.execute("INSERT INTO lora_trainer_dataset_items (id, dataset_id, media_ref) VALUES ('item', 'dataset', 'media')")
        cursor.execute(
            "INSERT INTO lora_trainer_runs (id, owner_user_id, dataset_version_id, base_model_id, config) VALUES ('run', 'user-1', 'version', 'model', '{}')"
        )
        cursor.execute("SELECT state FROM lora_trainer_dataset_items")
        item_state = cursor.fetchone()["state"]
        cursor.execute("SELECT state, step, events_offset FROM lora_trainer_runs")
        run = tuple(cursor.fetchone())

    assert item_state == "active"
    assert run == ("queued", 0, 0)


@pytest.mark.parametrize("table", sorted(EXPECTED_COLUMNS))
def test_a_row_without_its_required_fields_is_refused(plugin_db, table):
    tables.create_tables()
    with pytest.raises(sqlite3.IntegrityError):
        with plugin_db.get_cursor() as cursor:
            cursor.execute(f"INSERT INTO {table} (id) VALUES ('only-an-id')")


def test_create_tables_adds_the_variants_column_to_an_items_table_made_before_it_and_keeps_its_rows(plugin_db):
    with plugin_db.get_cursor() as cursor:
        cursor.execute(
            "CREATE TABLE lora_trainer_dataset_items (id TEXT PRIMARY KEY, dataset_id TEXT NOT NULL, media_ref TEXT NOT NULL, "
            "caption TEXT, state TEXT NOT NULL DEFAULT 'active', preflight TEXT, created_at TIMESTAMP, updated_at TIMESTAMP)"
        )
        cursor.execute("INSERT INTO lora_trainer_dataset_items (id, dataset_id, media_ref, caption) VALUES ('item', 'd', 'm', 'old')")

    tables.create_tables()
    tables.create_tables()

    assert _columns(plugin_db, "lora_trainer_dataset_items") == EXPECTED_COLUMNS["lora_trainer_dataset_items"]
    with plugin_db.get_cursor() as cursor:
        cursor.execute("SELECT caption, variants FROM lora_trainer_dataset_items")
        assert tuple(cursor.fetchone()) == ("old", None)
