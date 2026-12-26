import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from src.plugin_api.storage import SettingRepository, Settings

from . import PLUGIN_ID

ULID_RE = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
VERSIONS_DIR = "versions"
CACHE_DIR = "cache"
TMP_DIR = "tmp"


@dataclass(frozen=True)
class Roots:
    datasets: Path
    runs: Path

    @property
    def cache(self) -> Path:
        return self.runs.parent / CACHE_DIR

    @property
    def tmp(self) -> Path:
        return self.datasets.parent / TMP_DIR

    def ensure(self) -> None:
        for path in (self.datasets, self.runs):
            path.mkdir(parents=True, exist_ok=True)


_current: Optional[Roots] = None


def storage_dir() -> Path:
    return Path(Settings(SettingRepository()).get_file_storage_directory())


def default_roots() -> Roots:
    plugin_storage = storage_dir().absolute() / "plugins" / PLUGIN_ID
    return Roots(datasets=plugin_storage / "datasets", runs=plugin_storage / "runs")


def roots() -> Roots:
    global _current
    if _current is None:
        _current = default_roots()
    return _current


def check_ulid(value: str, kind: str) -> str:
    if not isinstance(value, str) or not ULID_RE.match(value):
        raise ValueError(f"a {kind} id is a 26-character ULID in upper-case Crockford base32")
    return value


def dataset_dir(roots: Roots, dataset_id: str) -> Path:
    return roots.datasets / check_ulid(dataset_id, "dataset")


def version_dir(roots: Roots, dataset_id: str, version_id: str) -> Path:
    return dataset_dir(roots, dataset_id) / VERSIONS_DIR / check_ulid(version_id, "version")


def run_dir(roots: Roots, run_id: str) -> Path:
    return roots.runs / check_ulid(run_id, "run")


def run_folder(run_id: str) -> Path:
    return run_dir(roots(), run_id).absolute()
