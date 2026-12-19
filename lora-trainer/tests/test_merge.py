import logging

import pytest
from backend import merge, monitor, purge, runs
from engine.checkpoint import CHECKPOINTS_DIR, LORA_FILE, MERGED_PREFIX, load_file, merged_steps, step_name

from .dataset_support import OWNER, make_user
from .result_support import checkpoint_path, finished, lora_state  # noqa: F401
from .run_support import walk
from .weight_support import catalogue  # noqa: F401

STEPS = (300, 600, 900, 1200, 1500)
MERGED_FROM = [900, 1200, 1500]
MERGED_PATH = f"{CHECKPOINTS_DIR}/{MERGED_PREFIX}{step_name(1500)}"


def rows(world):
    return runs.checkpoints_of(world.run["id"])


def merged_rows(world, step=STEPS[-1]):
    return [row for row in rows(world) if row["path"] == f"{CHECKPOINTS_DIR}/{MERGED_PREFIX}{step_name(step)}"]


def test_a_selecting_run_gets_one_merged_checkpoint_of_its_last_three_steps_without_samples_to_score(finished):
    world = finished(steps=STEPS)

    merge.ensure(world.run["id"])

    [row] = merged_rows(world)
    assert row["step"] == 1500
    assert (runs.samples_of(row), row["identity_score"]) == ([], None)
    assert merged_steps(world.folder / row["path"]) == MERGED_FROM
    state = load_file(world.folder / row["path"] / LORA_FILE)
    assert all((state[name] == tensor).all() for name, tensor in lora_state().items())
    assert len(rows(world)) == len(STEPS) + 1


def test_merging_twice_keeps_a_single_merged_checkpoint_and_logs_nothing(finished, caplog):
    world = finished(steps=STEPS)

    with caplog.at_level(logging.ERROR, logger=monitor.LOGGER.name):
        merge.ensure(world.run["id"])
        merge.ensure(world.run["id"])

    assert len(merged_rows(world)) == 1
    assert caplog.records == []


def test_two_checkpoints_are_merged_together(finished):
    world = finished(steps=(300, 600))

    merge.ensure(world.run["id"])

    [row] = merged_rows(world, 600)
    assert merged_steps(world.folder / row["path"]) == [300, 600]


@pytest.mark.parametrize("steps", [(), (300,)])
def test_a_run_with_fewer_than_two_checkpoints_is_not_merged(finished, steps):
    world = finished(steps=steps)

    merge.ensure(world.run["id"])

    assert [row["step"] for row in rows(world)] == list(steps)
    assert not list(world.folder.glob(f"{CHECKPOINTS_DIR}/{MERGED_PREFIX}*"))


@pytest.mark.parametrize("target", [runs.EXPORTING, runs.CANCELLED])
def test_a_run_that_is_exporting_or_cancelled_is_not_merged(finished, target):
    world = finished(steps=STEPS)
    runs.transition(world.run["id"], target)

    merge.ensure(world.run["id"])

    assert merged_rows(world) == []


def test_a_run_exported_before_the_merge_existed_gets_its_merged_checkpoint(finished):
    world = finished(steps=STEPS)
    runs.transition(world.run["id"], runs.EXPORTING)
    runs.exported(world.run["id"], world.checkpoints[1500]["id"], "lora-model-1")

    merge.ensure(world.run["id"])

    [row] = merged_rows(world)
    assert merged_steps(world.folder / row["path"]) == MERGED_FROM


def test_a_cleaned_up_run_is_not_merged_and_logs_nothing(finished, caplog):
    world = finished(steps=STEPS)
    runs.transition(world.run["id"], runs.EXPORTING)
    runs.exported(world.run["id"], world.checkpoints[1500]["id"], "lora-model-1")
    purge.purge(make_user(OWNER), world.run["id"])

    with caplog.at_level(logging.ERROR, logger=monitor.LOGGER.name):
        merge.ensure(world.run["id"])

    assert merged_rows(world) == []
    assert caplog.records == []


def test_a_run_still_training_is_not_merged(finished):
    world = finished(steps=STEPS)
    run = runs.insert(OWNER, world.version["id"], world.run["base_model_id"], world.run["base_model_sha256"], world.run["config"])
    walk(run, runs.TRAINING)

    merge.ensure(run["id"])

    assert runs.checkpoints_of(run["id"]) == []


def test_checkpoints_that_cannot_be_merged_leave_the_run_as_it_was_and_are_logged(finished, caplog):
    world = finished(steps=STEPS)
    (world.folder / checkpoint_path(1200) / LORA_FILE).write_bytes(b"not a safetensors file")
    before = rows(world)

    with caplog.at_level(logging.ERROR, logger=monitor.LOGGER.name):
        merge.ensure(world.run["id"])

    assert rows(world) == before
    assert world.run["id"] in caplog.text
    assert not list(world.folder.glob(f"{CHECKPOINTS_DIR}/{MERGED_PREFIX}*"))


def test_the_cleanup_keeps_a_chosen_merged_checkpoint_and_removes_the_steps(finished):
    world = finished(steps=STEPS)
    merge.ensure(world.run["id"])
    [row] = merged_rows(world)
    runs.transition(world.run["id"], runs.EXPORTING)
    runs.exported(world.run["id"], row["id"], "lora-model-1")
    user = make_user(OWNER)

    purge.purge(user, world.run["id"])

    assert sorted(path.name for path in (world.folder / CHECKPOINTS_DIR).iterdir()) == [f"{MERGED_PREFIX}{step_name(1500)}"]
    assert (world.folder / MERGED_PATH / LORA_FILE).is_file()
