from types import SimpleNamespace

import pytest

from backend import PLUGIN_ID, settings

GENERATION_FIRST = "generation_first"
PROTECTED_RUN = "protected_run"
HOURS = 24
DELAY_S = 30
QUOTA_GB = 100

EXPECTED_TABLE = {
    "allowed_group": ("string", None, None, None, ()),
    "gpu_policy": ("select", GENERATION_FIRST, None, None, (GENERATION_FIRST, PROTECTED_RUN)),
    "max_run_hours": ("number", HOURS, 1, 168, ()),
    "resume_delay_s": ("number", DELAY_S, 5, 600, ()),
    "disk_quota_gb": ("number", QUOTA_GB, 1, 10000, ()),
    "force_unvalidated_core": ("boolean", False, None, None, ()),
}


def stored(monkeypatch, rows):
    import src.plugin_api

    def get_plugin_setting(plugin_id, key):
        if plugin_id != PLUGIN_ID or key not in rows:
            return None
        return SimpleNamespace(setting_value=rows[key])

    monkeypatch.setattr(src.plugin_api, "PluginRepository", lambda: SimpleNamespace(get_plugin_setting=get_plugin_setting))


def test_the_table_lists_every_admin_setting_with_its_type_default_and_bounds():
    table = {spec.name: (spec.type, spec.default, spec.minimum, spec.maximum, spec.options) for spec in settings.SETTINGS}

    assert table == EXPECTED_TABLE


def test_every_default_lies_within_its_own_bounds_and_options():
    for spec in settings.SETTINGS:
        assert settings.parse_setting(spec.name, spec.default) == spec.default


@pytest.mark.parametrize(
    "name, raw, expected",
    [
        ("allowed_group", None, None),
        ("allowed_group", "", None),
        ("allowed_group", "   ", None),
        ("allowed_group", "group-7", "group-7"),
        ("allowed_group", " group-7 ", "group-7"),
        ("gpu_policy", None, GENERATION_FIRST),
        ("gpu_policy", PROTECTED_RUN, PROTECTED_RUN),
        ("gpu_policy", "Protected_Run", PROTECTED_RUN),
        ("gpu_policy", "turbo", GENERATION_FIRST),
        ("gpu_policy", 3, GENERATION_FIRST),
        ("max_run_hours", None, HOURS),
        ("max_run_hours", "6", 6),
        ("max_run_hours", "168", 168),
        ("max_run_hours", "0", HOURS),
        ("max_run_hours", "169", HOURS),
        ("max_run_hours", "2.5", HOURS),
        ("max_run_hours", "long", HOURS),
        ("max_run_hours", "true", HOURS),
        ("resume_delay_s", None, DELAY_S),
        ("resume_delay_s", "", DELAY_S),
        ("resume_delay_s", "5", 5),
        ("resume_delay_s", "4", DELAY_S),
        ("resume_delay_s", "601", DELAY_S),
        ("resume_delay_s", 45, 45),
        ("resume_delay_s", True, DELAY_S),
        ("disk_quota_gb", None, QUOTA_GB),
        ("disk_quota_gb", "250", 250),
        ("disk_quota_gb", "-1", QUOTA_GB),
        ("disk_quota_gb", "10001", QUOTA_GB),
        ("disk_quota_gb", [1], QUOTA_GB),
        ("force_unvalidated_core", None, False),
        ("force_unvalidated_core", "true", True),
        ("force_unvalidated_core", "True", True),
        ("force_unvalidated_core", "1", True),
        ("force_unvalidated_core", "false", False),
        ("force_unvalidated_core", "0", False),
        ("force_unvalidated_core", "maybe", False),
        ("force_unvalidated_core", True, True),
    ],
)
def test_a_stored_value_is_parsed_or_falls_back_to_the_default(name, raw, expected):
    assert settings.parse_setting(name, raw) == expected


def test_an_unknown_setting_is_an_error():
    with pytest.raises(KeyError):
        settings.parse_setting("nope", "1")


def test_with_nothing_stored_every_accessor_gives_its_default(monkeypatch):
    stored(monkeypatch, {})

    assert settings.allowed_group() is None
    assert settings.gpu_policy() == GENERATION_FIRST
    assert settings.max_run_hours() == HOURS
    assert settings.resume_delay_s() == DELAY_S
    assert settings.disk_quota_gb() == QUOTA_GB
    assert settings.force_unvalidated_core() is False


def test_the_accessors_read_the_values_stored_for_this_plugin(monkeypatch):
    stored(
        monkeypatch,
        {
            "allowed_group": "trainers",
            "gpu_policy": PROTECTED_RUN,
            "max_run_hours": "8",
            "resume_delay_s": "90",
            "disk_quota_gb": "40",
            "force_unvalidated_core": "true",
        },
    )

    assert settings.allowed_group() == "trainers"
    assert settings.gpu_policy() == PROTECTED_RUN
    assert settings.max_run_hours() == 8
    assert settings.resume_delay_s() == 90
    assert settings.disk_quota_gb() == 40
    assert settings.force_unvalidated_core() is True


def test_broken_stored_values_read_as_defaults_without_raising(monkeypatch):
    stored(
        monkeypatch,
        {
            "gpu_policy": "fastest",
            "max_run_hours": "1000",
            "resume_delay_s": "soon",
            "disk_quota_gb": "0",
            "force_unvalidated_core": "perhaps",
        },
    )

    assert settings.gpu_policy() == GENERATION_FIRST
    assert settings.max_run_hours() == HOURS
    assert settings.resume_delay_s() == DELAY_S
    assert settings.disk_quota_gb() == QUOTA_GB
    assert settings.force_unvalidated_core() is False
