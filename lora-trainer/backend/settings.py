from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, Tuple

from . import PLUGIN_ID

STRING = "string"
SELECT = "select"
NUMBER = "number"
BOOLEAN = "boolean"

GENERATION_FIRST = "generation_first"
PROTECTED_RUN = "protected_run"
GPU_POLICIES = (GENERATION_FIRST, PROTECTED_RUN)

ALLOWED_GROUP = "allowed_group"
GPU_POLICY = "gpu_policy"
MAX_RUN_HOURS = "max_run_hours"
RESUME_DELAY_S = "resume_delay_s"
DISK_QUOTA_GB = "disk_quota_gb"
FORCE_UNVALIDATED_CORE = "force_unvalidated_core"

TRUE_WORDS = ("1", "true", "yes", "on")
FALSE_WORDS = ("0", "false", "no", "off")


@dataclass(frozen=True)
class Setting:
    name: str
    type: str
    default: Any
    minimum: Optional[int] = None
    maximum: Optional[int] = None
    options: Tuple[str, ...] = ()


SETTINGS = (
    Setting(ALLOWED_GROUP, STRING, None),
    Setting(GPU_POLICY, SELECT, GENERATION_FIRST, options=GPU_POLICIES),
    Setting(MAX_RUN_HOURS, NUMBER, 24, 1, 168),
    Setting(RESUME_DELAY_S, NUMBER, 30, 5, 600),
    Setting(DISK_QUOTA_GB, NUMBER, 100, 1, 10000),
    Setting(FORCE_UNVALIDATED_CORE, BOOLEAN, False),
)
SETTINGS_BY_NAME: Dict[str, Setting] = {spec.name: spec for spec in SETTINGS}


def _parse_string(spec: Setting, text: str) -> Any:
    return text or spec.default


def _parse_select(spec: Setting, text: str) -> Any:
    wanted = text.lower()
    return wanted if wanted in spec.options else spec.default


def _parse_number(spec: Setting, text: str) -> Any:
    try:
        number = int(text)
    except ValueError:
        return spec.default
    if spec.minimum is not None and number < spec.minimum:
        return spec.default
    if spec.maximum is not None and number > spec.maximum:
        return spec.default
    return number


def _parse_boolean(spec: Setting, text: str) -> Any:
    word = text.lower()
    if word in TRUE_WORDS:
        return True
    if word in FALSE_WORDS:
        return False
    return spec.default


_PARSERS: Dict[str, Callable[[Setting, str], Any]] = {
    STRING: _parse_string,
    SELECT: _parse_select,
    NUMBER: _parse_number,
    BOOLEAN: _parse_boolean,
}


def parse_setting(name: str, raw: Any) -> Any:
    if name not in SETTINGS_BY_NAME:
        raise KeyError(f"{PLUGIN_ID} has no setting {name!r}")
    spec = SETTINGS_BY_NAME[name]
    if raw is None:
        return spec.default
    if isinstance(raw, bool) and spec.type != BOOLEAN:
        return spec.default
    if not isinstance(raw, (str, int, bool)):
        return spec.default
    return _PARSERS[spec.type](spec, str(raw).strip())


def get_setting(name: str) -> Any:
    from src.plugin_api import PluginRepository

    row = PluginRepository().get_plugin_setting(PLUGIN_ID, name)
    return parse_setting(name, None if row is None else row.setting_value)


def allowed_group() -> Optional[str]:
    return get_setting(ALLOWED_GROUP)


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
