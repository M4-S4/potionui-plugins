from datetime import UTC, datetime, timedelta

import pytest

from backend import gpu_guard

from .conftest import store_settings
from .dataset_support import TRAINERS
from .gpu_support import INVALIDATE, LOCAL, READ, REMOTE, card  # noqa: F401

NOW = datetime(2026, 3, 1, 12, 0, 0, tzinfo=UTC)
MEASURED = {"driver_peak_mib": 11483, "idle_mib": 862}
RUN = {"id": "run", "config": {"memory_preset": {"measured": MEASURED}}}
NEEDED = 11000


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
