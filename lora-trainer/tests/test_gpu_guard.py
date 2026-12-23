from datetime import UTC, datetime, timedelta

import pytest

from backend import gpu_guard

from .conftest import store_settings
from .dataset_support import TRAINERS
from .gpu_support import INVALIDATE, LOCAL, READ, REMOTE, card  # noqa: F401

NOW = datetime(2026, 3, 1, 12, 0, 0, tzinfo=UTC)
NEEDED = 11000
RENDER_NEEDED = 9000
MEASURED = {"driver_peak_mib": NEEDED - gpu_guard.HEADROOM_MIB, "idle_mib": 0}
RUN = {"id": "run", "config": {"memory_preset": {"measured": MEASURED}}}
DRAWN_RUN = {"id": "run", "config": {"memory_preset": {"measured": {**MEASURED, "render_peak_mib": RENDER_NEEDED - gpu_guard.HEADROOM_MIB}}}}
SHIPPED_PRESET = "moss-int8-12gb"
STALE_MEASURE = {"driver_peak_mib": 20000, "render_peak_mib": 19000, "idle_mib": 0}


def later(seconds):
    return NOW + timedelta(seconds=seconds)


@pytest.mark.parametrize("backend_id, local", [(LOCAL, True), (REMOTE, False), ("unheard-of", False)])
def test_a_generation_touches_the_card_only_on_a_backend_that_runs_on_this_host(card, backend_id, local):
    assert gpu_guard.is_local(backend_id) is local


def test_a_backend_list_that_cannot_be_read_counts_as_local(card):
    card.broken = True

    assert gpu_guard.is_local(REMOTE) is True


def test_the_card_is_clear_when_no_generation_ever_ran(trainers, card):
    assert gpu_guard.clear(NOW) is True


@pytest.mark.parametrize("delay, waited, clear", [(None, 29, False), (None, 30, True), ("60", 59, False), ("60", 60, True)])
def test_after_a_generation_the_card_is_clear_only_once_the_set_delay_has_passed(trainers, card, monkeypatch, delay, waited, clear):
    if delay is not None:
        store_settings(monkeypatch, {"allowed_group": TRAINERS, "resume_delay_s": delay})
    card.generating = True
    busy = gpu_guard.clear(NOW)
    card.generating = False

    assert (busy, gpu_guard.clear(later(waited))) == (False, clear)


def test_the_card_is_not_clear_while_a_generation_waits_for_it_and_the_delay_starts_when_it_stops_waiting(trainers, card):
    gpu_guard.enter()
    held = gpu_guard.clear(later(100))
    gpu_guard.leave(later(200))

    assert (held, gpu_guard.clear(later(229)), gpu_guard.clear(later(230))) == (False, False, True)


def test_two_waiting_generations_keep_the_card_until_both_stopped_waiting(trainers, card):
    gpu_guard.enter()
    gpu_guard.enter()
    gpu_guard.leave(NOW)

    assert gpu_guard.clear(later(1000)) is False


def test_a_generation_seen_without_any_run_still_starts_the_delay(trainers, card):
    gpu_guard.note(NOW)

    assert (gpu_guard.clear(later(29)), gpu_guard.clear(later(30))) == (False, True)


@pytest.mark.parametrize("free_gb, refused", [(10.75, False), (10.74, True), (11.9, False), (2.0, True)])
def test_a_run_is_admitted_only_with_the_free_memory_its_preset_was_measured_to_need(card, free_gb, refused):
    card.free_gb = free_gb

    refusal = gpu_guard.admit(RUN)

    assert (refusal is not None) is refused
    assert card.calls == [INVALIDATE, READ]


def test_a_refusal_gives_the_memory_read_and_the_memory_needed(card):
    card.free_gb = 8.0

    code, message = gpu_guard.admit(RUN)

    assert code == "not_enough_vram"
    assert str(NEEDED) in message and "8192" in message


def test_a_card_whose_memory_cannot_be_read_refuses_the_run(card):
    card.free_gb = None

    code, _message = gpu_guard.admit(RUN)

    assert code == "no_gpu"


def test_the_card_is_not_clear_while_another_feature_of_the_server_holds_a_model_and_the_delay_starts_after(trainers, card):
    card.leases = 1
    during = gpu_guard.clear(NOW)
    card.leases = 0

    assert (during, gpu_guard.clear(later(29)), gpu_guard.clear(later(30))) == (False, False, True)


def test_with_two_readings_of_this_host_the_lowest_one_decides(card):
    card.second_free_gb = 4.0

    code, message = gpu_guard.admit(RUN)

    assert code == "not_enough_vram" and "4096" in message


@pytest.mark.parametrize("free, refused", [(RENDER_NEEDED, False), (RENDER_NEEDED - 1, True)])
def test_drawing_samples_is_admitted_with_the_free_memory_measured_for_drawing(card, free, refused):
    card.free_gb = free / 1024

    refusal = gpu_guard.admit(DRAWN_RUN, render=True)

    assert (refusal is not None) is refused
    assert gpu_guard.admit(DRAWN_RUN) is not None


def test_a_drawing_refusal_names_the_drawing_and_its_need(card):
    card.free_gb = 4.0

    code, message = gpu_guard.admit(DRAWN_RUN, render=True)

    assert code == "not_enough_vram"
    assert message.startswith("Drawing the samples needs") and str(RENDER_NEEDED) in message


def test_a_preset_measured_without_drawing_asks_drawing_for_the_training_need(card):
    card.free_gb = (NEEDED - 1) / 1024

    code, message = gpu_guard.admit(RUN, render=True)

    assert code == "not_enough_vram" and str(NEEDED) in message


@pytest.mark.parametrize("render", [False, True])
def test_a_run_stored_with_an_older_measure_of_a_shipped_preset_needs_what_the_preset_measures_now(render):
    from engine import families

    shipped = next(preset for preset in families.get("moss_image").memory_presets if preset["id"] == SHIPPED_PRESET)
    run = {"config": {"family": "moss_image", "memory_preset": {"id": SHIPPED_PRESET, "measured": STALE_MEASURE}}}
    peak = gpu_guard.RENDER_PEAK if render else gpu_guard.RUN_PEAK

    assert gpu_guard.needed_mib(run, peak) == gpu_guard.preset_need_mib(shipped, peak) < STALE_MEASURE[gpu_guard.RENDER_PEAK]


@pytest.mark.parametrize("config", [
    {"family": "moss_image", "memory_preset": {"id": "gone", "measured": STALE_MEASURE}},
    {"family": "unheard-of", "memory_preset": {"id": SHIPPED_PRESET, "measured": STALE_MEASURE}},
])
def test_a_run_whose_preset_is_no_longer_shipped_keeps_the_measure_it_was_stored_with(config):
    assert gpu_guard.needed_mib({"config": config}) == STALE_MEASURE[gpu_guard.RUN_PEAK] + gpu_guard.HEADROOM_MIB


def test_a_model_the_plugin_itself_holds_keeps_the_card_busy_but_starts_no_delay(trainers, card):
    card.leases = 1
    with gpu_guard.own():
        during = gpu_guard.clear(NOW)
    card.leases = 0

    assert (during, gpu_guard.clear(later(1))) == (False, True)


def test_a_model_held_by_another_feature_while_the_plugin_holds_none_still_starts_the_delay(trainers, card):
    with gpu_guard.own():
        pass
    card.leases = 1
    during = gpu_guard.clear(NOW)
    card.leases = 0

    assert (during, gpu_guard.clear(later(1))) == (False, False)


def test_the_card_is_idle_since_the_last_time_it_was_busy_and_never_while_held(monkeypatch):
    start = datetime(2026, 12, 21, 1, 0, tzinfo=UTC)
    monkeypatch.setattr(gpu_guard, "LAST_BUSY", None)
    monkeypatch.setattr(gpu_guard, "HOLDS", 0)

    assert gpu_guard.idle_seconds(start) == float("inf")
    gpu_guard.note(start)
    assert gpu_guard.idle_seconds(start + timedelta(minutes=5)) == 300
    gpu_guard.enter()
    assert gpu_guard.idle_seconds(start + timedelta(minutes=9)) == 0
    gpu_guard.leave(start + timedelta(minutes=10))
    assert gpu_guard.idle_seconds(start + timedelta(minutes=12)) == 120


def test_the_size_of_the_card_is_the_one_of_the_smallest_local_card(card):
    assert gpu_guard.total_mib() == 12288
