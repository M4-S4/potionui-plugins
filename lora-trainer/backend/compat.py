from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, Optional, Tuple

from . import settings

if __name__.count(".") >= 2:
    from ..engine.core_versions import VALIDATED_CORE_VERSIONS
else:
    from engine.core_versions import VALIDATED_CORE_VERSIONS

ALL_FAMILIES = tuple(VALIDATED_CORE_VERSIONS)
SWITCH_HINT = "An administrator can allow it with the plugin setting for unvalidated core versions."


@dataclass(frozen=True)
class TrainingAvailability:
    available: bool
    reason: str
    core_version: Optional[str]
    families: Tuple[str, ...]


def core_version(app: Any) -> Optional[str]:
    version = getattr(app, "version", None)
    if not isinstance(version, str) or not version.strip():
        return None
    return version.strip()


def running_version() -> Optional[str]:
    try:
        from src.platform.version import POTIONUI_VERSION
    except ImportError:
        return None
    return core_version(SimpleNamespace(version=POTIONUI_VERSION))


def validated_versions() -> Tuple[str, ...]:
    return tuple(sorted({version for versions in VALIDATED_CORE_VERSIONS.values() for version in versions}))


def training_availability(version: Optional[str], forced: bool) -> TrainingAvailability:
    if forced:
        return TrainingAvailability(True, "", version, ALL_FAMILIES)
    if version is None:
        reason = f"Training is off because the version of PotionUI could not be read. {SWITCH_HINT}"
        return TrainingAvailability(False, reason, None, ())
    families = tuple(family for family, versions in VALIDATED_CORE_VERSIONS.items() if version in versions)
    if families:
        return TrainingAvailability(True, "", version, families)
    reason = (
        f"Training is off because it has not been validated on PotionUI {version} "
        f"(validated on {', '.join(validated_versions())}). {SWITCH_HINT}"
    )
    return TrainingAvailability(False, reason, version, ())


def training_status(app: Any) -> TrainingAvailability:
    return training_availability(core_version(app), settings.force_unvalidated_core())
