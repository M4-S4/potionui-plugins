import shutil

import pytest
from backend import disk, paths, purge, runs
from backend.errors import Conflict, NotFound
from engine.checkpoint import CHECKPOINTS_DIR, LIVE_FILE, LORA_FILE, OPTIMIZER_FILE, TEMPORARY_PREFIX, TRAINER_FILE
from engine.run_files import LATENT_CACHE, SAMPLES_DIR, TEXT_CACHE

from .dataset_support import ADMIN, OTHER, OWNER, make_user
from .result_support import STEPS, checkpoint_path, finished  # noqa: F401
from .weight_support import catalogue  # noqa: F401

KEPT_STEP, DROPPED_STEP = STEPS[1], STEPS[0]
OPTIMIZER_BYTES = 5000
CACHE_BYTES = 3000
LEFTOVER_BYTES = 700
MODEL_ID = "lora-model-1"
EVENTS = "events.jsonl"


def heavy(world):
    for step in STEPS:
        (world.folder / checkpoint_path(step) / OPTIMIZER_FILE).write_bytes(b"o" * OPTIMIZER_BYTES)
        (world.folder / checkpoint_path(step) / TRAINER_FILE).write_text("{}", encoding="utf-8")
    for cache in (TEXT_CACHE, LATENT_CACHE):
        (world.folder / cache).mkdir(parents=True)
        (world.folder / cache / "entry.safetensors").write_bytes(b"c" * CACHE_BYTES)
    leftover = world.folder / CHECKPOINTS_DIR / f"{TEMPORARY_PREFIX}abc"
    leftover.mkdir()
    (leftover / LORA_FILE).write_bytes(b"l" * LEFTOVER_BYTES)
    (world.folder / EVENTS).write_text("{}\n", encoding="utf-8")
    return world


def done(world, step=KEPT_STEP):
    runs.transition(world.run["id"], runs.EXPORTING)
    runs.exported(world.run["id"], world.checkpoints[step]["id"], MODEL_ID)
    return world


def lora_bytes(world, step):
    return (world.folder / checkpoint_path(step) / LORA_FILE).stat().st_size


def user(user_id=OWNER):
    return make_user(user_id, admin=user_id == ADMIN)


def test_the_cleanup_of_an_exported_run_announces_the_other_checkpoints_the_optimizer_states_and_the_caches(finished):  # noqa: F811
    world = done(heavy(finished()))
    expected = lora_bytes(world, DROPPED_STEP) + 2 * OPTIMIZER_BYTES + 2 + 2 * CACHE_BYTES + LEFTOVER_BYTES

    assert purge.estimate(user(), world.run["id"]) == {"bytes": expected}


def test_the_cleanup_frees_what_it_announced_and_keeps_the_chosen_model_the_samples_and_the_events(finished):  # noqa: F811
    world = done(heavy(finished()))
    kept = (world.folder / checkpoint_path(KEPT_STEP) / LORA_FILE).read_bytes()
    samples = sorted(path.name for path in (world.folder / SAMPLES_DIR).iterdir())
    announced = purge.estimate(user(), world.run["id"])["bytes"]
    before = disk.used_bytes(world.folder)

    freed = purge.purge(user(), world.run["id"])

    assert freed == {"bytes": announced} and before - disk.used_bytes(world.folder) == announced
    assert (world.folder / checkpoint_path(KEPT_STEP) / LORA_FILE).read_bytes() == kept
    assert not (world.folder / checkpoint_path(KEPT_STEP) / OPTIMIZER_FILE).exists()
    assert sorted(path.name for path in (world.folder / CHECKPOINTS_DIR).iterdir()) == [checkpoint_path(KEPT_STEP).split("/")[1]]
    assert not (world.folder / TEXT_CACHE).exists() and not (world.folder / LATENT_CACHE).exists()
    assert sorted(path.name for path in (world.folder / SAMPLES_DIR).iterdir()) == samples
    assert (world.folder / EVENTS).is_file()


def test_the_cleanup_of_an_averaged_run_removes_the_weights_to_resume_from_and_keeps_the_averaged_ones(finished):  # noqa: F811
    world = done(heavy(finished()))
    kept = world.folder / checkpoint_path(KEPT_STEP)
    before = purge.estimate(user(), world.run["id"])["bytes"]
    (kept / LIVE_FILE).write_bytes(b"w" * LEFTOVER_BYTES)

    assert purge.purge(user(), world.run["id"]) == {"bytes": before + LEFTOVER_BYTES}
    assert not (kept / LIVE_FILE).exists() and (kept / LORA_FILE).is_file()


def test_a_second_cleanup_finds_nothing_left_to_free(finished):  # noqa: F811
    world = done(heavy(finished()))
    purge.purge(user(), world.run["id"])

    assert purge.estimate(user(), world.run["id"]) == {"bytes": 0}
    assert purge.purge(user(), world.run["id"]) == {"bytes": 0}


def test_the_cleanup_of_a_cancelled_run_removes_every_checkpoint(finished):  # noqa: F811
    world = heavy(finished())
    runs.transition(world.run["id"], runs.CANCELLED)

    purge.purge(user(), world.run["id"])

    assert list((world.folder / CHECKPOINTS_DIR).iterdir()) == []
    assert (world.folder / SAMPLES_DIR).is_dir()


@pytest.mark.parametrize("state", [runs.SELECTING, runs.EXPORTING])
def test_a_run_that_can_still_be_exported_is_not_cleaned_up(finished, state):  # noqa: F811
    world = heavy(finished())
    if state == runs.EXPORTING:
        runs.transition(world.run["id"], runs.EXPORTING)
    before = disk.used_bytes(world.folder)

    for action in (purge.estimate, purge.purge):
        with pytest.raises(Conflict) as refused:
            action(user(), world.run["id"])
        assert refused.value.code == "run_not_final"
    assert disk.used_bytes(world.folder) == before


def test_another_user_cannot_clean_up_a_run_and_an_admin_can(finished):  # noqa: F811
    world = done(heavy(finished()))
    before = disk.used_bytes(world.folder)

    with pytest.raises(NotFound):
        purge.purge(user(OTHER), world.run["id"])
    untouched = disk.used_bytes(world.folder)

    assert untouched == before
    assert purge.purge(user(ADMIN), world.run["id"])["bytes"] > 0


def test_a_run_whose_folder_is_gone_has_nothing_to_free(finished):  # noqa: F811
    world = finished()
    runs.transition(world.run["id"], runs.CANCELLED)
    shutil.rmtree(world.folder)

    assert purge.purge(user(), world.run["id"]) == {"bytes": 0}



def test_a_cleanup_leaves_the_cache_shared_by_every_run_and_does_not_announce_it(finished):  # noqa: F811
    world = done(heavy(finished()))
    shared = paths.roots().cache / "text" / "entry.safetensors"
    shared.parent.mkdir(parents=True)
    shared.write_bytes(b"s" * CACHE_BYTES)
    announced = purge.estimate(user(), world.run["id"])["bytes"]

    assert purge.purge(user(), world.run["id"]) == {"bytes": announced}
    assert shared.read_bytes() == b"s" * CACHE_BYTES
    assert purge.estimate(user(), world.run["id"]) == {"bytes": 0}
