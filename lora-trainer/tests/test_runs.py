import itertools

import pytest
from backend import dataset_items, datasets, paths, runs
from backend.errors import Conflict, Forbidden, Invalid, NotFound

from .conftest import ULID
from .dataset_support import ADMIN, OTHER, OUTSIDER, OWNER
from .run_support import CONFIG, ERROR, MODEL, SHA256, at, create, move, user, walk

EARLY = "2026-01-01 00:00:00.000001"
LATER = "2026-01-01 00:00:00.000002"
PAIRS = list(itertools.product(runs.STATES, runs.STATES))
CANCELLED_AT_ONCE = (runs.QUEUED, runs.YIELDED, runs.INTERRUPTED, runs.SELECTING)
CHECKPOINT_PATHS = ("checkpoints/step-00000001", "checkpoints/step-00000002")
OTHER_STATES = [state for state in runs.STATES if state not in (*runs.RUNNING, runs.YIELDED)]


class Clock:
    def __init__(self):
        self.value = EARLY

    def __call__(self):
        return self.value


@pytest.fixture
def clock(monkeypatch):
    fake = Clock()
    monkeypatch.setattr(runs, "_now", fake)
    return fake


def test_a_new_run_is_queued_with_its_fields(trainers, clock):
    run = create()

    assert paths.check_ulid(run["id"], "run") == run["id"]
    assert {key: run[key] for key in ("owner_user_id", "dataset_version_id", "base_model_id", "base_model_sha256")} == {
        "owner_user_id": OWNER, "dataset_version_id": ULID, "base_model_id": MODEL, "base_model_sha256": SHA256,
    }
    assert (run["state"], run["step"], run["events_offset"], run["queued_at"]) == (runs.QUEUED, 0, 0, EARLY)
    assert (run["intent"], run["interrupted_by"], run["started_at"], run["finished_at"]) == (None, None, None, None)
    assert runs.find(run["id"]) == run


def test_the_config_comes_back_as_the_dict_that_was_given(trainers):
    assert runs.find(create()["id"])["config"] == CONFIG


def test_the_config_is_stored_as_canonical_json(trainers):
    from src.plugin_api import db

    run = create()
    with db.get_cursor() as cursor:
        cursor.execute(f"SELECT config FROM {datasets.RUNS_TABLE} WHERE id = ?", (run["id"],))
        stored = cursor.fetchone()["config"]

    assert stored == dataset_items.canonical_json(CONFIG)


def test_find_gives_none_for_an_unknown_run(trainers):
    assert runs.find(ULID) is None


ALLOWED = {
    "queued": {"preparing", "cancelled"},
    "preparing": {"caching", "yielded", "interrupted", "selecting", "failed", "cancelled"},
    "caching": {"training", "yielded", "interrupted", "failed", "cancelled"},
    "training": {"yielded", "interrupted", "selecting", "failed", "cancelled"},
    "yielded": {"preparing", "interrupted", "cancelled"},
    "interrupted": {"queued", "selecting", "cancelled"},
    "selecting": {"exporting", "queued", "cancelled"},
    "exporting": {"done", "selecting", "failed"},
    "done": {"exporting", "queued"},
    "failed": set(),
    "cancelled": set(),
}


def test_the_states_are_those_of_the_specification():
    assert set(runs.STATES) == set(ALLOWED)


@pytest.mark.parametrize("source, target", PAIRS)
def test_a_run_moves_only_along_the_allowed_transitions(trainers, source, target):
    run = at(source)

    if target in ALLOWED[source]:
        assert move(run, target)["state"] == target
    else:
        with pytest.raises(Conflict) as refused:
            move(run, target)
        assert refused.value.code == "invalid_transition"
        assert source in refused.value.message and target in refused.value.message
        assert runs.find(run["id"]) == run


def test_a_transition_of_an_unknown_run_is_not_found(trainers):
    with pytest.raises(NotFound) as refused:
        runs.transition(ULID, runs.PREPARING)

    assert refused.value.code == "run_not_found"


@pytest.mark.parametrize(
    "source, target, extra",
    [
        (runs.PREPARING, runs.INTERRUPTED, {}),
        (runs.PREPARING, runs.INTERRUPTED, {"interrupted_by": "cat"}),
        (runs.PREPARING, runs.FAILED, {}),
        (runs.PREPARING, runs.FAILED, {"error": "boom"}),
        (runs.PREPARING, runs.FAILED, {"error": ("boom",)}),
        (runs.PREPARING, runs.FAILED, {"error": (*ERROR, "extra")}),
        (runs.PREPARING, runs.FAILED, {"error": (ERROR[0], None)}),
        (runs.PREPARING, runs.FAILED, {"error": ERROR, "interrupted_by": runs.INTERRUPTERS[0]}),
        (runs.PREPARING, runs.INTERRUPTED, {"interrupted_by": runs.INTERRUPTERS[0], "error": "boom"}),
        (runs.QUEUED, runs.PREPARING, {"interrupted_by": runs.INTERRUPTERS[0]}),
        (runs.QUEUED, runs.PREPARING, {"error": ERROR}),
        (runs.QUEUED, runs.CANCELLED, {"error": ERROR}),
        (runs.QUEUED, "paused", {}),
    ],
)
def test_wrong_transition_details_are_a_programming_error_and_change_nothing(trainers, source, target, extra):
    run = at(source)

    with pytest.raises(ValueError):
        runs.transition(run["id"], target, **extra)

    assert runs.find(run["id"]) == run


def test_a_transition_stamps_the_update_time(trainers, clock):
    run = create()
    clock.value = LATER

    assert runs.transition(run["id"], runs.PREPARING)["updated_at"] == LATER


def test_the_first_preparation_stamps_the_start(trainers, clock):
    run = create()
    clock.value = LATER

    assert runs.transition(run["id"], runs.PREPARING)["started_at"] == LATER


@pytest.mark.parametrize("state", [runs.YIELDED, runs.INTERRUPTED])
def test_a_later_preparation_keeps_the_first_start(trainers, clock, state):
    run = at(state)
    if state == runs.INTERRUPTED:
        run = runs.transition(run["id"], runs.QUEUED)
    clock.value = LATER

    assert runs.transition(run["id"], runs.PREPARING)["started_at"] == EARLY


@pytest.mark.parametrize("interrupter", runs.INTERRUPTERS)
def test_an_interruption_records_who_interrupted(trainers, interrupter):
    run = at(runs.TRAINING)

    assert runs.transition(run["id"], runs.INTERRUPTED, interrupted_by=interrupter)["interrupted_by"] == interrupter


@pytest.mark.parametrize("interrupter, queued_at", [
    (runs.USER, LATER), (runs.ENGINE, LATER), (runs.SERVER, EARLY), (runs.GENERATION, EARLY), (runs.GPU, LATER),
])
def test_resuming_clears_who_interrupted_and_keeps_the_place_only_after_a_server_or_generation_interruption(
    trainers, clock, interrupter, queued_at,
):
    run = runs.transition(at(runs.PREPARING)["id"], runs.INTERRUPTED, interrupted_by=interrupter)
    clock.value = LATER

    resumed = runs.transition(run["id"], runs.QUEUED)

    assert (resumed["interrupted_by"], resumed["queued_at"]) == (None, queued_at)


def test_the_interrupters_are_the_user_the_engine_the_server_a_generation_and_the_graphics_card():
    assert set(runs.INTERRUPTERS) == {"user", "engine", "server", "generation", "gpu"}


def test_an_interruption_may_carry_its_reason_and_resuming_clears_it(trainers):
    run = at(runs.PREPARING)

    interrupted = runs.transition(run["id"], runs.INTERRUPTED, interrupted_by=runs.GPU, error=ERROR)
    resumed = runs.transition(run["id"], runs.QUEUED)

    assert (interrupted["error_code"], interrupted["error_message"]) == ERROR
    assert (resumed["error_code"], resumed["error_message"]) == (None, None)


def test_an_interruption_without_a_reason_keeps_none(trainers):
    run = runs.transition(at(runs.PREPARING)["id"], runs.INTERRUPTED, interrupted_by=runs.USER)

    assert (run["error_code"], run["error_message"]) == (None, None)


def test_the_intent_is_kept_while_the_run_stays_running(trainers):
    run = at(runs.PREPARING)
    runs.stop(user(OWNER), run["id"])

    run = runs.transition(run["id"], runs.CACHING)
    assert run["intent"] == runs.STOP
    assert runs.transition(run["id"], runs.TRAINING)["intent"] == runs.STOP


@pytest.mark.parametrize("target", runs.TRANSITIONS[runs.TRAINING])
def test_the_intent_is_cleared_when_the_run_leaves_the_running_states(trainers, target):
    run = at(runs.TRAINING)
    runs.cancel(user(OWNER), run["id"])

    assert move(run, target)["intent"] is None


@pytest.mark.parametrize("state", runs.STATES)
def test_only_a_final_state_stamps_the_finish(trainers, clock, state):
    run = create()
    clock.value = LATER

    finished_at = walk(run, state)["finished_at"]

    assert finished_at == (LATER if state in runs.FINAL else None)


def test_a_failure_records_its_error(trainers):
    run = at(runs.FAILED)

    assert (run["error_code"], run["error_message"]) == ERROR


def test_record_writes_the_step_and_the_events_offset(trainers, clock):
    run = create()
    clock.value = LATER

    runs.record(run["id"], step=40, events_offset=2048)

    stored = runs.find(run["id"])
    assert (stored["step"], stored["events_offset"], stored["updated_at"]) == (40, 2048, LATER)


def test_record_writes_only_what_it_is_given(trainers):
    run = create()
    runs.record(run["id"], step=40, events_offset=2048)

    runs.record(run["id"], step=50)
    runs.record(run["id"], events_offset=4096)

    stored = runs.find(run["id"])
    assert (stored["step"], stored["events_offset"]) == (50, 4096)


def test_record_of_an_unknown_run_is_not_found(trainers):
    with pytest.raises(NotFound) as refused:
        runs.record(ULID, step=1)

    assert refused.value.code == "run_not_found"


def test_get_refuses_a_malformed_id(trainers):
    with pytest.raises(Invalid) as refused:
        runs.get(user(OWNER), "../run")

    assert refused.value.code == "invalid_id"


def test_get_does_not_find_an_unknown_run(trainers):
    with pytest.raises(NotFound) as refused:
        runs.get(user(OWNER), ULID)

    assert refused.value.code == "run_not_found"


def test_get_hides_a_run_from_another_user(trainers):
    run = create()

    with pytest.raises(NotFound) as refused:
        runs.get(user(OTHER), run["id"])

    assert refused.value.code == "run_not_found"


@pytest.mark.parametrize("viewer", [OWNER, ADMIN])
def test_get_shows_a_run_to_its_owner_and_to_an_admin(trainers, viewer):
    run = create()

    assert runs.get(user(viewer), run["id"]) == run


def test_a_user_lists_their_own_runs_newest_first(trainers):
    first, _, second = create(), create(OTHER), create()

    assert [run["id"] for run in runs.list_for(user(OWNER))] == [second["id"], first["id"]]


def test_an_admin_lists_every_run_newest_first(trainers):
    created = [create(), create(OTHER), create(ADMIN)]

    assert runs.list_for(user(ADMIN)) == created[::-1]


def test_in_states_gives_the_runs_in_those_states_oldest_first(trainers):
    queued, training, cancelled, preparing = create(), at(runs.TRAINING), at(runs.CANCELLED), at(runs.PREPARING)

    assert runs.in_states((runs.QUEUED, *runs.RUNNING)) == [queued, training, preparing]
    assert runs.in_states((runs.CANCELLED,)) == [cancelled]
    assert runs.in_states((runs.DONE,)) == []


@pytest.mark.parametrize("state", runs.RUNNING)
def test_stopping_a_running_run_asks_the_engine_to_stop(trainers, state):
    run = at(state)

    stopped, signal = runs.stop(user(OWNER), run["id"])

    assert (stopped["state"], stopped["intent"], signal) == (state, runs.STOP, True)
    assert runs.find(run["id"]) == stopped


def test_stopping_a_yielded_run_interrupts_it_at_once(trainers):
    run = at(runs.YIELDED)

    stopped, signal = runs.stop(user(OWNER), run["id"])

    assert (stopped["state"], stopped["interrupted_by"], signal) == (runs.INTERRUPTED, runs.USER, False)


@pytest.mark.parametrize("state", OTHER_STATES)
def test_a_run_that_is_not_running_cannot_be_stopped(trainers, state):
    run = at(state)

    with pytest.raises(Conflict) as refused:
        runs.stop(user(OWNER), run["id"])

    assert refused.value.code == "run_not_running"
    assert runs.find(run["id"]) == run


def test_stop_does_not_downgrade_a_pending_cancel(trainers):
    run = at(runs.TRAINING)
    runs.cancel(user(OWNER), run["id"])

    stopped, signal = runs.stop(user(OWNER), run["id"])

    assert (stopped["intent"], signal) == (runs.CANCEL, True)


@pytest.mark.parametrize("state", CANCELLED_AT_ONCE)
def test_cancelling_a_run_that_is_not_working_cancels_it_at_once(trainers, state):
    run = at(state)

    cancelled, signal = runs.cancel(user(OWNER), run["id"])

    assert (cancelled["state"], signal) == (runs.CANCELLED, False)
    assert cancelled["finished_at"] is not None


@pytest.mark.parametrize("state", runs.RUNNING)
def test_cancelling_a_running_run_asks_the_engine_to_cancel(trainers, state):
    run = at(state)
    runs.stop(user(OWNER), run["id"])

    cancelled, signal = runs.cancel(user(OWNER), run["id"])

    assert (cancelled["state"], cancelled["intent"], signal) == (state, runs.CANCEL, True)


@pytest.mark.parametrize(
    "state, code",
    [(runs.EXPORTING, "run_exporting"), *((state, "run_finished") for state in runs.FINAL)],
)
def test_an_exporting_or_finished_run_cannot_be_cancelled(trainers, state, code):
    run = at(state)

    with pytest.raises(Conflict) as refused:
        runs.cancel(user(OWNER), run["id"])

    assert refused.value.code == code
    assert runs.find(run["id"]) == run


def test_resuming_an_interrupted_run_queues_it_again(trainers):
    run = at(runs.INTERRUPTED)

    assert runs.resume(user(OWNER), run["id"])["state"] == runs.QUEUED


@pytest.mark.parametrize("state", [state for state in runs.STATES if state != runs.INTERRUPTED])
def test_only_an_interrupted_run_can_be_resumed(trainers, state):
    run = at(state)

    with pytest.raises(Conflict) as refused:
        runs.resume(user(OWNER), run["id"])

    assert refused.value.code == "run_not_resumable"
    assert runs.find(run["id"]) == run


def test_an_outsider_who_lost_the_right_to_train_cannot_resume(trainers):
    run = at(runs.INTERRUPTED, OUTSIDER)

    with pytest.raises(Forbidden) as refused:
        runs.resume(user(OUTSIDER), run["id"])

    assert refused.value.code == "training_not_allowed"
    assert runs.find(run["id"]) == run


@pytest.mark.parametrize(
    "state, action",
    [(runs.TRAINING, runs.stop), (runs.TRAINING, runs.cancel), (runs.INTERRUPTED, runs.resume)],
)
def test_another_user_cannot_act_on_a_run(trainers, state, action):
    run = at(state)

    with pytest.raises(NotFound) as refused:
        action(user(OTHER), run["id"])

    assert refused.value.code == "run_not_found"
    assert runs.find(run["id"]) == run


@pytest.mark.parametrize(
    "state, action, expected",
    [(runs.YIELDED, runs.stop, runs.INTERRUPTED), (runs.QUEUED, runs.cancel, runs.CANCELLED), (runs.INTERRUPTED, runs.resume, runs.QUEUED)],
)
def test_an_admin_may_act_on_any_run(trainers, state, action, expected):
    run = at(state)

    action(user(ADMIN), run["id"])

    assert runs.find(run["id"])["state"] == expected


def test_a_resumed_run_is_queued_after_a_run_created_meanwhile(trainers):
    run = at(runs.INTERRUPTED)
    meanwhile = create()

    resumed = runs.resume(user(OWNER), run["id"])

    assert resumed["queued_at"] > meanwhile["queued_at"]


def test_absorb_applies_the_moves_the_step_the_checkpoints_and_the_offset_at_once(trainers, clock):
    run = at(runs.PREPARING)
    clock.value = LATER

    absorbed = runs.absorb(
        run["id"], events_offset=512, moves=((runs.CACHING, {}), (runs.TRAINING, {})), step=2,
        checkpoints=((1, CHECKPOINT_PATHS[0]), (2, CHECKPOINT_PATHS[1])),
    )

    assert absorbed == runs.find(run["id"])
    assert (absorbed["state"], absorbed["step"], absorbed["events_offset"], absorbed["updated_at"]) == (
        runs.TRAINING, 2, 512, LATER,
    )
    assert [(row["step"], row["path"]) for row in runs.checkpoints_of(run["id"])] == [(1, CHECKPOINT_PATHS[0]), (2, CHECKPOINT_PATHS[1])]


def test_absorb_applies_the_details_of_a_move(trainers):
    run = at(runs.TRAINING)

    absorbed = runs.absorb(
        run["id"], events_offset=64, moves=((runs.INTERRUPTED, {"interrupted_by": runs.SERVER}), (runs.QUEUED, {})),
    )

    assert (absorbed["state"], absorbed["queued_at"], absorbed["events_offset"]) == (runs.QUEUED, run["queued_at"], 64)


def test_absorb_skips_a_move_to_the_state_the_run_is_already_in(trainers):
    run = at(runs.CACHING)

    absorbed = runs.absorb(run["id"], events_offset=10, moves=((runs.CACHING, {}), (runs.TRAINING, {}), (runs.TRAINING, {})))

    assert absorbed["state"] == runs.TRAINING


def test_absorb_notes_an_error_without_changing_the_state(trainers):
    run = at(runs.TRAINING)

    absorbed = runs.absorb(run["id"], events_offset=10, error=ERROR)

    assert (absorbed["state"], absorbed["error_code"], absorbed["error_message"]) == (runs.TRAINING, *ERROR)


def test_absorb_fails_a_run_with_the_error_of_its_move(trainers, clock):
    run = at(runs.TRAINING)
    clock.value = LATER

    absorbed = runs.absorb(run["id"], events_offset=10, moves=((runs.FAILED, {"error": ERROR}),), step=7)

    assert (absorbed["state"], absorbed["step"], absorbed["error_code"], absorbed["error_message"]) == (runs.FAILED, 7, *ERROR)
    assert absorbed["finished_at"] == LATER


def test_absorb_with_nothing_but_the_offset_moves_the_offset(trainers):
    run = at(runs.TRAINING)

    absorbed = runs.absorb(run["id"], events_offset=99)

    assert {**absorbed, "events_offset": 0, "updated_at": None} == {**run, "updated_at": None}
    assert absorbed["events_offset"] == 99


def test_a_refused_move_leaves_everything_unwritten_the_offset_included(trainers):
    run = at(runs.PREPARING)

    with pytest.raises(Conflict) as refused:
        runs.absorb(
            run["id"], events_offset=512, moves=((runs.CACHING, {}), (runs.YIELDED, {}), (runs.TRAINING, {})), step=3,
            error=ERROR, checkpoints=((3, CHECKPOINT_PATHS[0]),),
        )

    assert refused.value.code == "invalid_transition"
    assert runs.find(run["id"]) == run
    assert runs.checkpoints_of(run["id"]) == []


def test_wrong_move_details_are_a_programming_error_and_change_nothing(trainers):
    run = at(runs.TRAINING)

    with pytest.raises(ValueError):
        runs.absorb(run["id"], events_offset=8, moves=((runs.INTERRUPTED, {}),))

    assert runs.find(run["id"]) == run


def test_absorb_of_an_unknown_run_is_not_found(trainers):
    with pytest.raises(NotFound) as refused:
        runs.absorb(ULID, events_offset=1)

    assert refused.value.code == "run_not_found"


def test_absorb_keeps_one_checkpoint_row_per_step_of_a_run(trainers):
    run, other = at(runs.TRAINING), at(runs.TRAINING)
    runs.absorb(run["id"], events_offset=10, checkpoints=((1, CHECKPOINT_PATHS[0]),))

    runs.absorb(run["id"], events_offset=20, checkpoints=((1, CHECKPOINT_PATHS[1]), (2, CHECKPOINT_PATHS[1]), (2, CHECKPOINT_PATHS[0])))
    runs.absorb(other["id"], events_offset=10, checkpoints=((1, CHECKPOINT_PATHS[1]),))

    assert [(row["step"], row["path"]) for row in runs.checkpoints_of(run["id"])] == [(1, CHECKPOINT_PATHS[0]), (2, CHECKPOINT_PATHS[1])]
    assert [(row["step"], row["path"]) for row in runs.checkpoints_of(other["id"])] == [(1, CHECKPOINT_PATHS[1])]


def test_checkpoint_rows_have_an_id_and_come_by_step(trainers):
    run = at(runs.TRAINING)
    runs.absorb(run["id"], events_offset=10, checkpoints=((5, CHECKPOINT_PATHS[1]), (2, CHECKPOINT_PATHS[0])))

    rows = runs.checkpoints_of(run["id"])

    assert [row["step"] for row in rows] == [2, 5]
    assert all(paths.check_ulid(row["id"], "checkpoint") == row["id"] and row["run_id"] == run["id"] for row in rows)
    assert len({row["id"] for row in rows}) == 2


def test_a_run_without_checkpoints_has_none(trainers):
    assert runs.checkpoints_of(at(runs.TRAINING)["id"]) == []


def test_a_scored_checkpoint_keeps_its_samples_and_score_and_the_others_are_untouched(trainers):
    run = at(runs.SELECTING)
    runs.absorb(run["id"], events_offset=10, checkpoints=((1, CHECKPOINT_PATHS[0]), (2, CHECKPOINT_PATHS[1])))
    first, second = runs.checkpoints_of(run["id"])
    samples = [{"path": "samples/step-00000001-0.png", "prompt_index": 0, "seed": 1}]

    runs.score_checkpoint(first["id"], samples, 0.75)
    runs.score_checkpoint(second["id"], [], None)

    rows = runs.checkpoints_of(run["id"])
    assert [(runs.samples_of(row), row["identity_score"]) for row in rows] == [(samples, 0.75), ([], None)]


def test_a_checkpoint_never_scored_has_no_samples(trainers):
    run = at(runs.SELECTING)
    runs.absorb(run["id"], events_offset=10, checkpoints=((1, CHECKPOINT_PATHS[0]),))

    assert runs.samples_of(runs.checkpoints_of(run["id"])[0]) is None


def test_an_exported_run_is_done_with_its_chosen_checkpoint_and_output_model(trainers, clock):
    run = at(runs.EXPORTING)
    clock.value = LATER

    done = runs.exported(run["id"], "checkpoint-1", "model-9")

    assert (done["state"], done["chosen_checkpoint_id"], done["output_model_id"]) == (runs.DONE, "checkpoint-1", "model-9")
    assert (done["finished_at"], done["updated_at"]) == (LATER, LATER)
    assert runs.find(run["id"]) == done


def test_a_second_export_keeps_the_first_finish_and_forgets_the_test_of_the_first_file(trainers, clock):
    run = at(runs.EXPORTING)
    first = runs.exported(run["id"], "checkpoint-1", "model-9")
    runs.load_tested(run["id"], "generation-1")
    clock.value = LATER

    runs.transition(run["id"], runs.EXPORTING)
    second = runs.exported(run["id"], "checkpoint-2", "model-10")

    assert (second["state"], second["chosen_checkpoint_id"], second["output_model_id"]) == (runs.DONE, "checkpoint-2", "model-10")
    assert (second["finished_at"], second["updated_at"]) == (first["finished_at"], LATER)
    assert second["load_test_generation_id"] is None


@pytest.mark.parametrize("state", [state for state in runs.STATES if state != runs.EXPORTING])
def test_only_an_exporting_run_can_be_marked_exported_and_a_refusal_writes_nothing(trainers, state):
    run = at(state)

    with pytest.raises(Conflict) as refused:
        runs.exported(run["id"], "checkpoint-1", "model-9")

    assert refused.value.code == "invalid_transition"
    assert runs.find(run["id"]) == run


STEERED = {
    "training": {"max_steps": 100}, "optimizer": {"name": "adamw", "lr": 0.0001},
    "checkpoints": {"every_steps": 50}, "samples": {"every_steps": 25},
}
STEERABLE = (runs.QUEUED, *runs.RUNNING, runs.YIELDED, runs.INTERRUPTED)


def steered_at(state):
    return walk(create(config=STEERED), state)


def doubled(config):
    return {**config, "checkpoints": {"every_steps": config["checkpoints"]["every_steps"] * 2}}


@pytest.mark.parametrize("state", runs.RUNNING)
def test_a_running_run_without_a_pending_end_can_be_steered(trainers, state):
    run = at(state)

    assert runs.steer(user(OWNER), run["id"]) == runs.find(run["id"]) == run


@pytest.mark.parametrize("state", [state for state in runs.STATES if state not in runs.RUNNING])
def test_a_run_that_is_not_running_cannot_be_steered(trainers, state):
    run = at(state)

    with pytest.raises(Conflict) as refused:
        runs.steer(user(OWNER), run["id"])

    assert refused.value.code == "run_not_running"


@pytest.mark.parametrize("action", [runs.stop, runs.cancel])
def test_a_run_asked_to_end_cannot_be_steered(trainers, action):
    run = at(runs.TRAINING)
    action(user(OWNER), run["id"])

    with pytest.raises(Conflict) as refused:
        runs.steer(user(OWNER), run["id"])

    assert refused.value.code == "run_not_running"


@pytest.mark.parametrize("state", STEERABLE)
def test_a_run_that_has_not_finished_training_stores_its_edited_config_and_says_whether_the_engine_runs(trainers, state):
    run = steered_at(state)

    changed, signal = runs.reconfigure(user(OWNER), run["id"], doubled)

    assert changed["config"] == doubled(STEERED) == runs.find(run["id"])["config"]
    assert (changed["state"], signal) == (state, state in runs.RUNNING)


@pytest.mark.parametrize("state", [state for state in runs.STATES if state not in STEERABLE])
def test_a_run_that_has_finished_training_keeps_its_config(trainers, state):
    run = steered_at(state)

    with pytest.raises(Conflict) as refused:
        runs.reconfigure(user(OWNER), run["id"], doubled)

    assert refused.value.code == "run_training_over"
    assert runs.find(run["id"]) == run


def test_an_edit_that_refuses_leaves_the_config_as_it_was(trainers):
    run = steered_at(runs.TRAINING)

    def refuse(config):
        raise Invalid("invalid_option", "no")

    with pytest.raises(Invalid):
        runs.reconfigure(user(OWNER), run["id"], refuse)

    assert runs.find(run["id"]) == run


def test_resuming_with_an_edit_queues_the_run_with_the_edited_config(trainers):
    run = steered_at(runs.INTERRUPTED)

    resumed = runs.resume(user(OWNER), run["id"], doubled)

    assert (resumed["state"], resumed["config"]) == (runs.QUEUED, doubled(STEERED))


def test_a_refused_resume_does_not_apply_its_edit(trainers):
    run = steered_at(runs.TRAINING)

    with pytest.raises(Conflict):
        runs.resume(user(OWNER), run["id"], doubled)

    assert runs.find(run["id"]) == run


@pytest.mark.parametrize("action", [runs.steer, lambda viewer, run_id: runs.reconfigure(viewer, run_id, doubled)])
def test_another_user_cannot_steer_a_run(trainers, action):
    run = steered_at(runs.TRAINING)

    with pytest.raises(NotFound):
        action(user(OTHER), run["id"])

    assert runs.find(run["id"]) == run


def interrupted_with_a_checkpoint(owner=OWNER, **details):
    run = at(runs.TRAINING, owner)
    runs.absorb(run["id"], events_offset=0, step=640, checkpoints=[(640, "checkpoints/step-000640")])
    return runs.transition(run["id"], runs.INTERRUPTED, **(details or {"interrupted_by": runs.USER}))


def test_finishing_an_interrupted_run_opens_its_choice_of_checkpoint_and_clears_the_interruption(trainers):
    run = interrupted_with_a_checkpoint(interrupted_by=runs.GPU, error=ERROR)

    finished = runs.finish(user(OWNER), run["id"])

    assert (finished["state"], finished["step"]) == (runs.SELECTING, 640)
    assert (finished["interrupted_by"], finished["error_code"], finished["error_message"]) == (None, None, None)
    with pytest.raises(Conflict) as refused:
        runs.resume(user(OWNER), run["id"])
    assert refused.value.code == "run_not_resumable"


@pytest.mark.parametrize("state", [state for state in runs.STATES if state != runs.INTERRUPTED])
def test_only_an_interrupted_run_can_be_finished_early(trainers, state):
    run = at(state)

    with pytest.raises(Conflict) as refused:
        runs.finish(user(OWNER), run["id"])

    assert refused.value.code == "run_not_interrupted"
    assert runs.find(run["id"]) == run


def test_another_user_cannot_finish_a_run_and_an_admin_can(trainers):
    run = interrupted_with_a_checkpoint()

    with pytest.raises(NotFound):
        runs.finish(user(OTHER), run["id"])
    assert runs.find(run["id"]) == run

    assert runs.finish(user(ADMIN), run["id"])["state"] == runs.SELECTING
