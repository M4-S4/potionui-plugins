from pathlib import Path

import pytest

from backend import PLUGIN_ID, paths

from .conftest import OTHER_ULID, ULID

BAD_IDS = ["", "../escape", "01m4ngddgasnz1sfy7236c95qw", ULID[:-1], ULID + "0", "01M4NGDDGASNZ1SFY7236C95Q/", "01M4NGDDGASNZ1SFY7236C95QI", None, 12]


def test_default_roots_hang_off_the_storage_directory(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "storage_dir", lambda: tmp_path / "storage")

    roots = paths.default_roots()

    assert roots.datasets == tmp_path / "storage" / "plugins" / PLUGIN_ID / "datasets"
    assert roots.runs == tmp_path / "storage" / "plugins" / PLUGIN_ID / "runs"
    assert list(tmp_path.iterdir()) == []


def test_default_roots_are_absolute_against_the_working_directory_of_the_moment(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "storage_dir", lambda: Path("storage"))
    monkeypatch.chdir(tmp_path)

    roots = paths.default_roots()
    monkeypatch.chdir(tmp_path.parent)

    assert roots.datasets == tmp_path / "storage" / "plugins" / PLUGIN_ID / "datasets"
    assert roots.runs.is_absolute()
    assert roots.runs == tmp_path / "storage" / "plugins" / PLUGIN_ID / "runs"


def test_roots_are_computed_once(monkeypatch):
    calls = []
    monkeypatch.setattr(paths, "_current", None)
    monkeypatch.setattr(paths, "storage_dir", lambda: calls.append(1) or Path("storage"))

    assert paths.roots() is paths.roots()
    assert calls == [1]


def test_roots_are_frozen(roots):
    with pytest.raises(AttributeError):
        roots.runs = Path("elsewhere")


def test_ensure_creates_both_roots_and_nothing_else(roots, tmp_path):
    roots.ensure()
    roots.ensure()

    created = sorted(path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob("*"))
    assert created == [
        "storage",
        "storage/plugins",
        f"storage/plugins/{PLUGIN_ID}",
        f"storage/plugins/{PLUGIN_ID}/datasets",
        f"storage/plugins/{PLUGIN_ID}/runs",
    ]


def test_builders_place_each_folder_under_its_root(roots):
    assert paths.dataset_dir(roots, ULID) == roots.datasets / ULID
    assert paths.version_dir(roots, ULID, OTHER_ULID) == roots.datasets / ULID / "versions" / OTHER_ULID
    assert paths.run_dir(roots, ULID) == roots.runs / ULID


def test_builders_create_nothing(roots, tmp_path):
    paths.dataset_dir(roots, ULID)
    paths.version_dir(roots, ULID, OTHER_ULID)
    paths.run_dir(roots, ULID)

    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("value", BAD_IDS)
def test_a_dataset_id_that_is_not_a_ulid_is_refused(roots, value):
    with pytest.raises(ValueError, match="dataset id"):
        paths.dataset_dir(roots, value)


@pytest.mark.parametrize("value", BAD_IDS)
def test_a_version_id_that_is_not_a_ulid_is_refused(roots, value):
    with pytest.raises(ValueError, match="version id"):
        paths.version_dir(roots, ULID, value)


def test_a_version_under_a_bad_dataset_id_is_refused(roots):
    with pytest.raises(ValueError, match="dataset id"):
        paths.version_dir(roots, "../escape", ULID)


@pytest.mark.parametrize("value", BAD_IDS)
def test_a_run_id_that_is_not_a_ulid_is_refused(roots, value):
    with pytest.raises(ValueError, match="run id"):
        paths.run_dir(roots, value)
