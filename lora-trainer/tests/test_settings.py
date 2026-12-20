import pytest

from backend import PLUGIN_ID, settings

from .conftest import store_settings

GENERATION_FIRST = "generation_first"
PROTECTED_RUN = "protected_run"
HOURS = 24
DELAY_S = 30
QUOTA_GB = 100


ACCESSORS = {
    "allowed_group": settings.allowed_group,
    "gpu_policy": settings.gpu_policy,
    "max_run_hours": settings.max_run_hours,
    "resume_delay_s": settings.resume_delay_s,
    "disk_quota_gb": settings.disk_quota_gb,
    "force_unvalidated_core": settings.force_unvalidated_core,
}


def test_with_nothing_stored_every_accessor_gives_its_default(monkeypatch):
    store_settings(monkeypatch, {})

    assert settings.allowed_group() is None
    assert settings.gpu_policy() == GENERATION_FIRST
    assert settings.max_run_hours() == HOURS
    assert settings.resume_delay_s() == DELAY_S
    assert settings.disk_quota_gb() == QUOTA_GB
    assert settings.force_unvalidated_core() is False


@pytest.mark.parametrize(
    "name, raw, expected",
    [
        ("allowed_group", "", None),
        ("allowed_group", "   ", None),
        ("allowed_group", "group-7", "group-7"),
        ("allowed_group", " group-7 ", "group-7"),
        ("gpu_policy", PROTECTED_RUN, PROTECTED_RUN),
        ("gpu_policy", "Protected_Run", PROTECTED_RUN),
        ("gpu_policy", GENERATION_FIRST, GENERATION_FIRST),
        ("gpu_policy", "turbo", GENERATION_FIRST),
        ("max_run_hours", "6", 6),
        ("max_run_hours", "1", 1),
        ("max_run_hours", "168", 168),
        ("max_run_hours", "0", 1),
        ("max_run_hours", "169", 168),
        ("max_run_hours", "2.5", HOURS),
        ("max_run_hours", "long", HOURS),
        ("resume_delay_s", "", DELAY_S),
        ("resume_delay_s", "5", 5),
        ("resume_delay_s", "600", 600),
        ("resume_delay_s", "4", 5),
        ("resume_delay_s", "601", 600),
        ("disk_quota_gb", "250", 250),
        ("disk_quota_gb", "10000", 10000),
        ("disk_quota_gb", "-1", 1),
        ("disk_quota_gb", "10001", 10000),
        ("force_unvalidated_core", "true", True),
        ("force_unvalidated_core", "1", True),
        ("force_unvalidated_core", "false", False),
        ("force_unvalidated_core", "maybe", False),
    ],
)
def test_a_stored_value_is_read_through_the_manifest_with_its_bounds_and_options(monkeypatch, name, raw, expected):
    store_settings(monkeypatch, {name: raw})

    value = ACCESSORS[name]()

    assert value == expected
    assert type(value) is type(expected)


def test_the_settings_are_asked_for_this_plugin(monkeypatch):
    asked = []
    from src.plugin_api import storage

    monkeypatch.setattr(storage, "plugin_settings", lambda plugin_id: asked.append(plugin_id) or {"gpu_policy": PROTECTED_RUN})

    assert settings.gpu_policy() == PROTECTED_RUN
    assert asked == [PLUGIN_ID]
