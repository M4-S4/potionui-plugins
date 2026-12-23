from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Sequence

from . import compat

BLOCKING = "blocking"
WARNING = "warning"
GIGABYTE = 10**9
TRAINING = "Training"
DRAWING = "Drawing the samples"
NO_GPU = "This server has no graphics card that training can use."


@dataclass(frozen=True)
class Finding:
    code: str
    severity: str
    message: str
    item_id: Optional[str] = None
    detail: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Summary:
    findings: tuple
    can_launch: bool


def summarize(findings: Sequence[Finding]) -> Summary:
    findings = tuple(findings)
    return Summary(findings, all(finding.severity != BLOCKING for finding in findings))


def check_weights(accepts: Callable, path: Path) -> List[Finding]:
    try:
        accepts(path)
    except Exception as error:
        return [Finding("weights_refused", BLOCKING, f"The base model cannot be trained on: {error}")]
    return []


def check_disk(free_bytes: int, needed_bytes: int) -> List[Finding]:
    if free_bytes >= needed_bytes:
        return []
    return [Finding(
        "not_enough_disk", BLOCKING,
        f"The run needs about {needed_bytes / GIGABYTE:.1f} GB of disk space and {free_bytes / GIGABYTE:.1f} GB are free. Free some space first.",
        detail={"free_bytes": free_bytes, "needed_bytes": needed_bytes},
    )]


def check_quota(used_bytes: int, needed_bytes: int, quota_gb: float) -> List[Finding]:
    if used_bytes + needed_bytes <= quota_gb * GIGABYTE:
        return []
    return [Finding(
        "over_disk_quota", BLOCKING,
        f"The run needs about {needed_bytes / GIGABYTE:.1f} GB and the trainer already uses {used_bytes / GIGABYTE:.1f} GB "
        f"of its {quota_gb} GB quota. Delete old runs or datasets, or ask an administrator to raise the quota.",
        detail={"used_bytes": used_bytes, "needed_bytes": needed_bytes, "quota_gb": quota_gb},
    )]


def check_gpu(free_mib: Optional[int]) -> List[Finding]:
    return [Finding("no_gpu", BLOCKING, NO_GPU)] if free_mib is None else []


def check_vram(free_mib: Optional[int], needed_mib: int, task: str = TRAINING) -> List[Finding]:
    if free_mib is None:
        return check_gpu(free_mib)
    if free_mib >= needed_mib:
        return []
    return [Finding(
        "not_enough_vram", BLOCKING,
        f"{task} needs {needed_mib} MiB of free graphics memory and {free_mib} MiB are free. Close what uses the graphics card and try again.",
        detail={"free_mib": free_mib, "needed_mib": needed_mib},
    )]


def check_core(version: Optional[str], forced: bool) -> List[Finding]:
    availability = compat.training_availability(version, forced)
    if availability.available:
        return []
    return [Finding("core_not_validated", BLOCKING, availability.reason)]


def check_family(family: str, availability) -> List[Finding]:
    if not availability.available or family in availability.families:
        return []
    return [Finding(
        "core_not_validated", BLOCKING,
        f"Training this model family is off because it has not been validated on PotionUI {availability.core_version}. {compat.SWITCH_HINT}",
        detail={"family": family},
    )]
