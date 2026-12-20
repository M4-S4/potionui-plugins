from typing import Any, Optional

from . import PLUGIN_ID

GENERATION_FIRST = "generation_first"
PROTECTED_RUN = "protected_run"

ALLOWED_GROUP = "allowed_group"
GPU_POLICY = "gpu_policy"
MAX_RUN_HOURS = "max_run_hours"
RESUME_DELAY_S = "resume_delay_s"
DISK_QUOTA_GB = "disk_quota_gb"
FORCE_UNVALIDATED_CORE = "force_unvalidated_core"


def get_setting(name: str) -> Any:
    from src.plugin_api.storage import plugin_settings

    return plugin_settings(PLUGIN_ID)[name]


def allowed_group() -> Optional[str]:
    return (get_setting(ALLOWED_GROUP) or "").strip() or None


def gpu_policy() -> str:
    return get_setting(GPU_POLICY)


def max_run_hours() -> int:
    return get_setting(MAX_RUN_HOURS)


def resume_delay_s() -> int:
    return get_setting(RESUME_DELAY_S)


def disk_quota_gb() -> int:
    return get_setting(DISK_QUOTA_GB)


def force_unvalidated_core() -> bool:
    return get_setting(FORCE_UNVALIDATED_CORE)
