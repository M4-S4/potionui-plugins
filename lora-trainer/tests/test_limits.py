from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
import src.plugin_api.limits as core_limits
from backend import datasets, limits, paths, preflight, runs
from src.plugin_api.limits import LimitStatus

from .dataset_support import OTHER, OWNER, make_user
from .run_support import create, move

GB = 10**9
RESETS = datetime(2027, 1, 1, tzinfo=UTC)


def moment(hour, day=20):
    return datetime(2026, 12, day, hour, tzinfo=UTC)


def stamp(value):
    return value.strftime(runs.TIMESTAMP_FORMAT)


@pytest.fixture
def clock(monkeypatch):
    current = {"now": moment(0)}
    monkeypatch.setattr(runs, "_now", lambda: stamp(current["now"]))
    return current


def at_hour(clock, hour, run, *targets, day=20):
    clock["now"] = moment(hour, day)
    for target in targets:
        run = move(run, target)
    return run


def write(folder, size):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "file.bin").write_bytes(b"x" * size)


@pytest.fixture
def statuses(monkeypatch):
    known = {}

    def limit_status(user_id, kind):
        found = known.get(kind)
        if isinstance(found, Exception):
            raise found
        return found or LimitStatus(kind=kind)

    monkeypatch.setattr(core_limits, "limit_status", limit_status)
    return known


def test_the_disk_of_a_user_counts_their_datasets_and_runs_and_nothing_else(trainers):
    mine = datasets.create(make_user(OWNER), "Mine", "character", "zxq", "woman")
    theirs = datasets.create(make_user(OTHER), "Theirs", "character", "qqz", "man")
    my_run, their_run = create(OWNER), create(OTHER)
    roots = paths.roots()
    write(paths.dataset_dir(roots, mine["id"]) / "images", 300)
    write(paths.run_dir(roots, my_run["id"]), 40)
    write(paths.dataset_dir(roots, theirs["id"]), 7000)
    write(paths.run_dir(roots, their_run["id"]), 7000)
    write(roots.cache, 9000)

    assert limits.disk_used(OWNER) == 340
    assert limits.measure_disk(SimpleNamespace(user_id=OWNER, window_start=None, window_end=None)) == 340


def test_training_hours_count_the_time_runs_hold_the_card_inside_the_window_and_not_their_pauses(trainers, clock):
    run = at_hour(clock, 10, create(OWNER), runs.PREPARING, runs.CACHING)
    run = at_hour(clock, 11, run, runs.YIELDED)
    run = at_hour(clock, 12, run, runs.PREPARING, runs.CACHING, runs.TRAINING)
    run = at_hour(clock, 14, run, runs.SELECTING)
    at_hour(clock, 15, create(OWNER), runs.PREPARING)
    old = at_hour(clock, 1, create(OWNER), runs.PREPARING, day=1)
    at_hour(clock, 3, old, runs.FAILED, day=1)
    at_hour(clock, 11, create(OTHER), runs.PREPARING)
    at_hour(clock, 16, run, runs.EXPORTING, runs.DONE)

    assert limits.training_hours(OWNER, moment(10).replace(minute=30), moment(23), now=moment(16)) == pytest.approx(3.5)
    assert limits.training_hours(OWNER, None, None, now=moment(16)) == pytest.approx(6.0)


def test_the_hours_measure_reads_the_window_the_core_gives(trainers, clock):
    run = at_hour(clock, 1, create(OWNER), runs.PREPARING, day=1)
    at_hour(clock, 4, run, runs.FAILED, day=1)

    context = SimpleNamespace(user_id=OWNER, window_start=moment(2, day=1), window_end=moment(3, day=1))

    assert limits.measure_hours(context) == pytest.approx(1.0)


def test_the_core_never_admits_a_generation_against_a_trainer_limit():
    assert limits.never_applies(SimpleNamespace(point="submit")) is False


def test_a_run_that_would_pass_the_disk_of_the_plan_is_refused_with_both_sizes(trainers, statuses):
    statuses[limits.DISK] = LimitStatus(kind=limits.DISK, limit=5 * GB, used=4 * GB, contact_line="Write to the admin.")

    finding = next(found for found in limits.findings(OWNER, 2 * GB) if found.code == "over_plan_disk")

    assert finding.severity == preflight.BLOCKING
    assert "5.0 GB" in finding.message and "4.0 GB" in finding.message and "2.0 GB" in finding.message
    assert finding.message.endswith("Write to the admin.")
    assert finding.detail == {"limit_bytes": 5 * GB, "used_bytes": 4 * GB, "needed_bytes": 2 * GB}
    assert limits.findings(OWNER, GB) == []


def test_a_user_who_spent_the_training_hours_of_the_plan_is_refused_until_the_reset(trainers, statuses):
    statuses[limits.HOURS] = LimitStatus(kind=limits.HOURS, limit=10, used=10.25, resets_at=RESETS)

    finding = next(found for found in limits.findings(OWNER, 0) if found.code == "over_plan_hours")

    assert finding.severity == preflight.BLOCKING
    assert "10 hours" in finding.message and "10.2" in finding.message and "2027-01-01 00:00 UTC" in finding.message
    assert finding.detail == {"limit_hours": 10, "used_hours": 10.25, "resets_at": "2027-01-01T00:00:00+00:00"}

    statuses[limits.HOURS] = LimitStatus(kind=limits.HOURS, limit=10, used=9.5, resets_at=RESETS)
    assert limits.findings(OWNER, 0) == []


def test_an_exempt_unlimited_or_unreadable_limit_refuses_nothing(trainers, statuses):
    statuses[limits.DISK] = LimitStatus(kind=limits.DISK, limit=GB, exempt=True)
    statuses[limits.HOURS] = RuntimeError("plans are not ready")

    assert limits.findings(OWNER, 50 * GB) == []
