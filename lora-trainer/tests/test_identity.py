import math

import pytest
from backend import identity, merge, runs
from engine.checkpoint import CHECKPOINTS_DIR, merged_name
from engine.run_files import PNG_SUFFIX, SAMPLES_DIR

from .result_support import FakeFaces, faces, finished, sample_name, sample_path  # noqa: F401
from .weight_support import catalogue  # noqa: F401

HALF = 1 / math.sqrt(2)
SMALL, LARGE = 2, 10


def scores(world):
    return {row["step"]: row["identity_score"] for row in runs.checkpoints_of(world.run["id"])}


def stored_samples(world):
    return {row["step"]: runs.samples_of(row) for row in runs.checkpoints_of(world.run["id"])}


def show_dataset(faces, world):
    first, second, _ = world.images
    faces.show(first, (SMALL, (0.0, 9.0)), (LARGE, (1.0, 0.0)))
    faces.show(second, (LARGE, (0.0, 1.0)))


def test_each_checkpoint_scores_the_mean_similarity_of_the_largest_face_of_its_samples_to_the_dataset(finished, faces):
    world = finished(steps=(100, 200, 300))
    show_dataset(faces, world)
    faces.show(sample_name(100, 0), (LARGE, (1.0, 0.0)))
    faces.show(sample_name(200, 0), (LARGE, (0.0, 2.0)))
    faces.show(sample_name(200, 1), (SMALL, (-1.0, 0.0)), (LARGE, (3.0, 3.0)))

    rows = identity.score(world.run["id"], identity.face_vectors(faces.detect, faces.embed))

    assert rows == runs.checkpoints_of(world.run["id"])
    assert scores(world)[100] == pytest.approx(HALF)
    assert scores(world)[200] == pytest.approx((HALF + 1) / 2)
    assert scores(world)[300] is None


def test_the_samples_of_a_checkpoint_are_its_files_with_their_prompt_index_and_seed_in_label_order(finished, faces):
    from engine import run_files

    world = finished()
    (world.folder / sample_path(1000, 0)).write_bytes(b"other step")
    (world.folder / "samples" / "notes.txt").write_text("not a sample", encoding="utf-8")
    (world.folder / sample_path(100, world.prompts + 1)).write_bytes(b"a refined image")
    (world.folder / "samples" / sample_name(100, 0).replace("-0.", "-x.")).write_bytes(b"not a label")
    seeds = world.run["config"]["samples"]["seeds"]
    labels = {100: [*range(world.prompts), world.prompts + 1], 200: range(world.prompts)}

    identity.score(world.run["id"], identity.face_vectors(faces.detect, faces.embed))

    assert stored_samples(world) == {
        step: [
            {"path": sample_path(step, label), "prompt_index": label % world.prompts, "seed": run_files.sample_seed(seeds, label), "score": None}
            for label in labels[step]
        ]
        for step in (100, 200)
    }
    assert run_files.sample_seed(seeds, world.prompts + 1) not in seeds


def test_a_checkpoint_without_sample_files_has_no_samples_and_no_score(finished, faces):
    world = finished()
    show_dataset(faces, world)
    for index in range(world.prompts):
        (world.folder / sample_path(200, index)).unlink()

    identity.score(world.run["id"], identity.face_vectors(faces.detect, faces.embed))

    assert stored_samples(world)[200] == [] and scores(world)[200] is None


def test_a_dataset_without_a_face_leaves_every_score_empty_without_an_error(finished, faces):
    world = finished()
    faces.show(sample_name(100, 0), (LARGE, (1.0, 0.0)))

    identity.score(world.run["id"], identity.face_vectors(faces.detect, faces.embed))

    assert scores(world) == {100: None, 200: None}
    assert all(len(samples) == world.prompts for samples in stored_samples(world).values())


def test_a_checkpoint_already_scored_is_not_computed_again(finished, faces):
    world = finished()
    show_dataset(faces, world)
    faces.show(sample_name(100, 0), (LARGE, (1.0, 0.0)))
    identity.score(world.run["id"], identity.face_vectors(faces.detect, faces.embed))
    before = runs.checkpoints_of(world.run["id"])
    later = FakeFaces()
    later.show(sample_name(100, 0), (LARGE, (0.0, 1.0)))

    assert identity.score(world.run["id"], identity.face_vectors(later.detect, later.embed)) == before
    assert later.detected == [] and later.embedded == []


def test_only_the_checkpoints_not_yet_scored_have_their_samples_looked_at(finished, faces):
    world = finished()
    show_dataset(faces, world)
    runs.score_checkpoint(world.checkpoints[100]["id"], [], None)

    identity.score(world.run["id"], identity.face_vectors(faces.detect, faces.embed))

    looked_at = [name for call in faces.detected for name in call]
    assert sorted(looked_at) == sorted([*world.images, *(sample_name(200, index) for index in range(world.prompts))])


def test_a_merged_checkpoint_drawn_again_lists_and_scores_its_own_samples_not_those_of_its_last_step(finished, faces):
    world = finished(steps=(100, 200, 300))
    merge.ensure(world.run["id"])
    show_dataset(faces, world)
    name = merged_name((100, 200, 300))
    [drawn] = [row for row in runs.checkpoints_of(world.run["id"]) if row["path"] == f"{CHECKPOINTS_DIR}/{name}"]
    runs.unscore(drawn["id"])
    for index in range(world.prompts):
        (world.folder / SAMPLES_DIR / f"{name}-{index}{PNG_SUFFIX}").write_bytes(b"merged sample")
    faces.show(f"{name}-0{PNG_SUFFIX}", (LARGE, (1.0, 0.0)))

    identity.score(world.run["id"], identity.face_vectors(faces.detect, faces.embed))

    [merged] = [row for row in runs.checkpoints_of(world.run["id"]) if row["path"] == f"{CHECKPOINTS_DIR}/{name}"]
    assert [sample["path"] for sample in runs.samples_of(merged)] == [f"{SAMPLES_DIR}/{name}-{index}{PNG_SUFFIX}" for index in range(world.prompts)]
    assert merged["identity_score"] == pytest.approx(HALF)


def test_without_a_score_there_is_no_margin():
    assert identity.margin([]) is None and identity.margin([None, None]) is None


def test_few_images_take_the_measured_spread_of_one_image_and_more_images_narrow_the_margin():
    few = identity.margin([0.6, 0.62, None])
    expected = identity.CONFIDENCE * identity.PRIOR_SPREAD / 2 ** 0.5

    assert few == pytest.approx(expected)
    assert identity.margin([0.6] * 4) == pytest.approx(identity.CONFIDENCE * identity.PRIOR_SPREAD / 2)


def test_from_five_images_the_margin_uses_their_own_spread():
    scores = [0.5, 0.6, 0.7, 0.6, 0.6]

    assert identity.margin(scores) == pytest.approx(identity.CONFIDENCE * 0.070710678 / 5 ** 0.5)
    assert identity.margin([0.6] * 5) == 0
