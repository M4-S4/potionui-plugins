import logging
from types import SimpleNamespace

import pytest
from backend import checkpoints, disk, export, extend, launcher, merge, monitor, purge, removal, renders, runs
from backend.errors import Conflict, Invalid, NotFound
from engine.checkpoint import CHECKPOINTS_DIR, COMPLETE_FILE, LORA_FILE, OPTIMIZER_FILE, TRAINER_FILE, merged_name
from engine.run_files import SAMPLES_DIR

from .dataset_support import ADMIN, OTHER, OWNER, make_user
from .result_support import checkpoint_path, finished  # noqa: F401
from .weight_support import catalogue  # noqa: F401

STEPS = (300, 600, 900)
LAST = STEPS[-1]
MODEL_ID = "lora-model-1"


@pytest.fixture
def world(finished, monkeypatch):
    monkeypatch.setattr(renders, "JOBS", {})
    world = finished(steps=STEPS)
    for step in STEPS:
        (world.folder / checkpoint_path(step) / COMPLETE_FILE).touch()
    (world.folder / checkpoint_path(LAST) / OPTIMIZER_FILE).write_bytes(b"o" * 500)
    (world.folder / checkpoint_path(LAST) / TRAINER_FILE).write_text('{"elapsed_s": 90}', encoding="utf-8")
    return world


def exported(world, step):
    runs.transition(world.run["id"], runs.EXPORTING)
    runs.exported(world.run["id"], world.checkpoints[step]["id"], MODEL_ID)


def remove(world, *steps, user_id=OWNER):
    ids = [world.checkpoints[step]["id"] for step in steps]
    return removal.remove(make_user(user_id, admin=user_id == ADMIN), world.run["id"], ids)


def kept(world):
    return sorted(path.name for path in (world.folder / CHECKPOINTS_DIR).iterdir())


def named(*steps):
    return [checkpoint_path(step).split("/")[1] for step in steps]


def merged(world):
    return next(row for row in runs.checkpoints_of(world.run["id"]) if checkpoints.is_merged(row))


@pytest.mark.parametrize("state", [runs.SELECTING, runs.DONE])
def test_a_deleted_checkpoint_loses_its_files_only_and_frees_what_it_took(world, state):
    if state == runs.DONE:
        exported(world, LAST)
    samples = sorted((world.folder / SAMPLES_DIR).iterdir())
    listed = runs.checkpoints_of(world.run["id"])
    before = disk.used_bytes(world.folder)

    freed = remove(world, 600)

    assert freed > 0 and before - disk.used_bytes(world.folder) == freed
    assert kept(world) == named(300, 900)
    assert sorted((world.folder / SAMPLES_DIR).iterdir()) == samples
    assert runs.checkpoints_of(world.run["id"]) == listed
    assert runs.find(world.run["id"])["state"] == state


def test_several_checkpoints_are_deleted_at_once_and_one_named_twice_counts_once(world):
    sizes = [checkpoints.size(world.run["id"], world.checkpoints[step]) for step in (300, 600)]

    assert remove(world, 300, 600, 300) == sum(sizes)
    assert kept(world) == named(900)
    assert [checkpoints.size(world.run["id"], world.checkpoints[step]) for step in (300, 600)] == [0, 0]


@pytest.mark.parametrize("state", [state for state in runs.STATES if state not in runs.EXPORTABLE])
def test_the_checkpoints_of_a_run_that_is_not_finished_are_not_deleted(world, monkeypatch, state):
    run = {**runs.find(world.run["id"]), "state": state}
    monkeypatch.setattr(runs, "find", lambda _run_id: run)

    with pytest.raises(Conflict) as refused:
        remove(world, 300)

    assert refused.value.code == "run_not_selecting"
    assert kept(world) == named(*STEPS)


def test_deleting_an_older_step_keeps_the_added_steps_possible_and_deleting_the_last_one_ends_them(world):
    remove(world, 300)
    assert extend.state(world.run)["step"] == LAST

    remove(world, LAST)
    assert extend.state(world.run)["refusal"] == extend.NO_TRAINING_STATE[1]


def test_the_exported_checkpoint_can_be_deleted_then_no_longer_exported_and_the_run_still_cleans_up(world):
    exported(world, LAST)

    remove(world, LAST)

    with pytest.raises(Conflict) as refused:
        export.export(make_user(OWNER), world.run["id"], world.checkpoints[LAST]["id"], "again")
    assert refused.value.code == "checkpoint_file_missing"
    run = runs.find(world.run["id"])
    assert (run["state"], run["output_model_id"]) == (runs.DONE, MODEL_ID)
    purge.purge(make_user(OWNER), world.run["id"])
    assert kept(world) == []


def test_a_merge_outlives_the_steps_it_came_from(world):
    merge.ensure(world.run["id"])

    remove(world, *STEPS)

    assert kept(world) == [merged_name(STEPS)]
    assert checkpoints.has_file(world.run["id"], merged(world))


def test_a_deleted_merge_names_its_steps_stays_deleted_and_comes_back_in_its_row_when_asked(world):
    run_id, user = world.run["id"], make_user(OWNER)
    merge.ensure(run_id)
    row = merged(world)

    removal.remove(user, run_id, [row["id"]])
    merge.ensure(run_id)

    assert not checkpoints.has_file(run_id, row)
    assert checkpoints.merged_steps(run_id, row) == list(STEPS)
    again = merge.create(user, run_id, [world.checkpoints[step]["id"] for step in STEPS])
    assert again["id"] == row["id"] and checkpoints.has_file(run_id, row)
    assert len(runs.checkpoints_of(run_id)) == len(STEPS) + 1


@pytest.mark.parametrize("status", [renders.RUNNING, renders.DONE])
def test_no_checkpoint_is_deleted_while_samples_are_drawn_for_the_run(world, monkeypatch, status):
    monkeypatch.setattr(launcher, "alive", lambda engine: True)
    renders.JOBS[world.run["id"]] = renders.Job(SimpleNamespace(), world.checkpoints[300]["id"], "step", status=status)

    if status == renders.DONE:
        assert remove(world, 600) > 0
        return
    with pytest.raises(Conflict) as refused:
        remove(world, 600)
    assert refused.value.code == "render_busy"
    assert kept(world) == named(*STEPS)


def test_one_wrong_or_already_deleted_checkpoint_refuses_the_whole_request(world):
    user = make_user(OWNER)
    with pytest.raises(NotFound) as unknown:
        removal.remove(user, world.run["id"], [world.checkpoints[300]["id"], "unknown"])
    remove(world, 600)
    with pytest.raises(Conflict) as gone:
        remove(world, 300, 600)
    with pytest.raises(Invalid) as empty:
        removal.remove(user, world.run["id"], [])

    assert [refusal.value.code for refusal in (unknown, gone, empty)] == ["checkpoint_not_found", "checkpoint_file_missing", "no_checkpoint_chosen"]
    assert kept(world) == named(300, 900)


def test_another_user_cannot_delete_a_checkpoint_and_an_admin_can(world):
    with pytest.raises(NotFound) as refused:
        remove(world, 300, user_id=OTHER)
    assert refused.value.code == "run_not_found" and kept(world) == named(*STEPS)

    assert remove(world, 300, user_id=ADMIN) > 0


def test_a_checkpoint_whose_files_are_in_use_stays_whole_and_is_logged(world, monkeypatch, caplog):
    def held(_self, _target):
        raise PermissionError("in use")

    with monkeypatch.context() as patch:
        patch.setattr(type(world.folder), "rename", held)
        with caplog.at_level(logging.ERROR, logger=monitor.LOGGER.name), pytest.raises(Conflict) as refused:
            remove(world, 300)

    assert refused.value.code == "checkpoint_not_deleted" and world.run["id"] in caplog.text
    assert kept(world) == named(*STEPS) and (world.folder / checkpoint_path(300) / LORA_FILE).is_file()
    assert remove(world, 300) > 0
