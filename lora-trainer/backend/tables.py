from . import database

_COLUMNS = {
    "lora_trainer_datasets": """
        id TEXT PRIMARY KEY,
        owner_user_id TEXT NOT NULL,
        name TEXT NOT NULL,
        recipe TEXT NOT NULL,
        trigger_word TEXT,
        class_word TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    """,
    "lora_trainer_dataset_items": """
        id TEXT PRIMARY KEY,
        dataset_id TEXT NOT NULL,
        media_ref TEXT NOT NULL,
        caption TEXT,
        state TEXT NOT NULL DEFAULT 'active',
        preflight TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    """,
    "lora_trainer_dataset_versions": """
        id TEXT PRIMARY KEY,
        dataset_id TEXT NOT NULL,
        fingerprint TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    """,
    "lora_trainer_runs": """
        id TEXT PRIMARY KEY,
        owner_user_id TEXT NOT NULL,
        dataset_version_id TEXT NOT NULL,
        base_model_id TEXT NOT NULL,
        base_model_sha256 TEXT,
        config TEXT NOT NULL,
        state TEXT NOT NULL DEFAULT 'queued',
        step INTEGER NOT NULL DEFAULT 0,
        error_code TEXT,
        error_message TEXT,
        chosen_checkpoint_id TEXT,
        output_model_id TEXT,
        intent TEXT,
        interrupted_by TEXT,
        queued_at TIMESTAMP,
        events_offset INTEGER NOT NULL DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        started_at TIMESTAMP,
        finished_at TIMESTAMP,
        load_test_generation_id TEXT
    """,
    "lora_trainer_checkpoints": """
        id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL,
        step INTEGER NOT NULL,
        path TEXT NOT NULL,
        samples TEXT,
        identity_score REAL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    """,
    "lora_trainer_run_spans": """
        id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL,
        owner_user_id TEXT NOT NULL,
        started_at TIMESTAMP NOT NULL,
        ended_at TIMESTAMP
    """,
}

_ADDED = {
    "lora_trainer_dataset_items": {"variants": "TEXT", "styled_captions": "TEXT", "captioned_for": "TEXT"},
    "lora_trainer_runs": {"start_after": "TIMESTAMP", "idle_minutes": "INTEGER", "finished_step": "INTEGER"},
}

TABLE_NAMES = tuple(_COLUMNS)


def create_tables() -> None:
    with database.cursor() as cursor:
        for name, columns in _COLUMNS.items():
            cursor.execute(f"CREATE TABLE IF NOT EXISTS {name} ({columns})")
        for name, added in _ADDED.items():
            cursor.execute(f"PRAGMA table_info({name})")
            present = {row["name"] for row in cursor.fetchall()}
            for column, kind in added.items():
                if column not in present:
                    cursor.execute(f"ALTER TABLE {name} ADD COLUMN {column} {kind}")
