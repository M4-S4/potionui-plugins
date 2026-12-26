from functools import cache

from . import dataset_versions, datasets, queue, runs, weights
from .engine_modules import families, protocol

CONFIG = "config"
BASE_MODEL = "base_model"
RUN_FIELDS = (
    "id", "owner_user_id", "dataset_version_id", "base_model_id", "state", "step", "intent", "interrupted_by",
    "error_code", "error_message", CONFIG, "created_at", "updated_at", "queued_at", "started_at", "finished_at",
    "chosen_checkpoint_id", "output_model_id", "start_after", "idle_minutes", "finished_step",
)
DATASET_FIELDS = ("id", "name", "recipe", "trigger_word", "class_word", "cover")
CHECKPOINT_FIELDS = ("id", "step", "path", "samples", "identity_score", "created_at")
EVENT_FIELDS = {
    protocol.STARTED: ("resumed_step", "device"),
    protocol.PHASE: ("phase",),
    protocol.COUNT: ("phase", "done", "total"),
    protocol.PROGRESS: ("step", "total", "loss", "loss_ema", "lr", "it_s", "vram_peak_mb", "vram_reserved_mb", "eta_s"),
    protocol.SAMPLE: ("step", "path", "prompt_index", "prompt", "seed"),
    protocol.CHECKPOINT: ("step", "path"),
    protocol.RELEASED: (),
    protocol.WARNING: ("message",),
    protocol.ERROR: ("class",),
    protocol.FINISHED: ("status", "step"),
    protocol.MEMORY: ("phase", "step", "allocated_mb", "reserved_mb", "peak_allocated_mb", "peak_reserved_mb", "free_mb", "total_mb"),
}
ALWAYS = ("type", "ts")


def dataset_id_of(run):
    version = dataset_versions.find(run["dataset_version_id"])
    return version["dataset_id"] if version else None


def base_model(run, facts=weights.file_facts):
    family = (run[CONFIG] or {}).get("family")
    return {"family": families.get(family).label if family in families.FAMILIES else None, **facts(run["base_model_id"])}


def run_view(run):
    position = queue.position(run["id"]) if run["state"] == runs.QUEUED else None
    return {**{name: run[name] for name in RUN_FIELDS}, "queue_position": position, "dataset_id": dataset_id_of(run)}


def with_datasets(user, listed):
    owned = {dataset["id"]: dataset for dataset in datasets.list_for(user)}
    facts = cache(weights.file_facts)
    return [
        {**view, "dataset": _dataset(owned.get(view["dataset_id"])), BASE_MODEL: base_model(view, facts)} for view in map(run_view, listed)
    ]


def _dataset(dataset):
    return {name: dataset[name] for name in DATASET_FIELDS} if dataset else None


def listed(user):
    return with_datasets(user, runs.list_for(user))


def detailed(user, run_id):
    run = runs.get(user, run_id)
    checkpoints = [{name: row[name] for name in CHECKPOINT_FIELDS} for row in runs.checkpoints_of(run_id)]
    return {**run_view(run), "checkpoints": checkpoints, BASE_MODEL: base_model(run)}


def event_view(event):
    fields = EVENT_FIELDS.get(event.get("type")) if isinstance(event, dict) else None
    if fields is None:
        return None
    return {name: event[name] for name in (*ALWAYS, *fields) if name in event}
