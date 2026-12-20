import logging
from datetime import UTC, datetime

from . import datasets, disk, paths, runs
from .preflight import BLOCKING, GIGABYTE, Finding

LOGGER = logging.getLogger("plugins.lora-trainer")
DISK = "lora-trainer.disk"
HOURS = "lora-trainer.training_hours"
SECONDS_PER_HOUR = 3600
RESET_FORMAT = "%Y-%m-%d %H:%M UTC"


def disk_used(user_id) -> int:
    roots = paths.roots()
    folders = [
        *(paths.dataset_dir(roots, dataset_id) for dataset_id in datasets.ids_of(user_id)),
        *(paths.run_dir(roots, run["id"]) for run in runs.owned_by(user_id)),
    ]
    return sum(disk.used_bytes(folder) for folder in folders if folder.exists())


def _moment(value):
    return datetime.strptime(value, runs.TIMESTAMP_FORMAT).replace(tzinfo=UTC)


def training_hours(user_id, start, end, now=None) -> float:
    now = now or datetime.now(UTC)
    seconds = 0.0
    for started_at, ended_at in runs.spans_of(user_id):
        first = _moment(started_at)
        last = now if ended_at is None else _moment(ended_at)
        if start is not None:
            first = max(first, start)
        if end is not None:
            last = min(last, end)
        seconds += max(0.0, (last - first).total_seconds())
    return seconds / SECONDS_PER_HOUR


def measure_disk(context) -> float:
    return float(disk_used(context.user_id))


def measure_hours(context) -> float:
    return training_hours(context.user_id, context.window_start, context.window_end)


def never_applies(request) -> bool:
    return False


def _status(user_id, kind):
    from src.plugin_api import limits as core_limits

    try:
        status = core_limits.limit_status(user_id, kind)
    except Exception:
        LOGGER.warning("Could not read the %s limit of user %s; not enforcing it", kind, user_id, exc_info=True)
        return None
    return status if status.limited and status.used is not None else None


def _contact(status):
    return f" {status.contact_line.strip()}" if status.contact_line.strip() else ""


def _disk_finding(status, needed_bytes):
    if status.used + needed_bytes <= status.limit:
        return []
    return [Finding(
        "over_plan_disk", BLOCKING,
        f"Your plan allows {status.limit / GIGABYTE:.1f} GB for training datasets and runs. You use {status.used / GIGABYTE:.1f} GB "
        f"and this run needs about {needed_bytes / GIGABYTE:.1f} GB. Delete old runs or datasets.{_contact(status)}",
        detail={"limit_bytes": status.limit, "used_bytes": status.used, "needed_bytes": needed_bytes},
    )]


def _hours_finding(status, _needed_bytes):
    if status.used < status.limit:
        return []
    resets = status.resets_at
    return [Finding(
        "over_plan_hours", BLOCKING,
        f"Your plan allows {status.limit:g} hours of training per month and you have used {status.used:.1f}. "
        f"Training opens again on {resets.astimezone(UTC).strftime(RESET_FORMAT)}.{_contact(status)}",
        detail={"limit_hours": status.limit, "used_hours": status.used, "resets_at": resets.astimezone(UTC).isoformat()},
    )]


CHECKS = {DISK: _disk_finding, HOURS: _hours_finding}


def findings(user_id, needed_bytes):
    found = []
    for kind, check in CHECKS.items():
        status = _status(user_id, kind)
        if status is not None:
            found.extend(check(status, needed_bytes))
    return found
