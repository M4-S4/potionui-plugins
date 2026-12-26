import numpy as np
import pytest
from backend import cutouts, identity, live_scores, runs
from PIL import Image

from .cutout_support import cutter, scene  # noqa: F401
from .result_support import finished, sample_path  # noqa: F401
from .test_routes_runs import RUNS, data, published, site, stops  # noqa: F401
from .weight_support import catalogue  # noqa: F401

SIDE = 40
WHOLE = {"likeness": "image", "whole_images": True}
CUT = {"likeness": "cutout", "whole_images": False}


@pytest.fixture
def embedder(monkeypatch):
    from src.plugin_api import media

    seen = []

    def embed(images):
        found = []
        for image in images:
            seen.append(image)
            with Image.open(image) as picture:
                found.append([float(value) for value in np.asarray(picture.convert("RGB"), dtype=np.float64).mean(axis=(0, 1)) + 1.0])
        return found

    monkeypatch.setattr(media, "image_embedder", lambda: {"model": "fake", "available": True, "device": "cpu"})
    monkeypatch.setattr(media, "embed_images", embed)
    return seen


@pytest.fixture
def world(finished, cutter, embedder):  # noqa: F811
    made = finished(recipe="creature", steps=(100, 200))
    version = identity.dataset_versions.folder(made.run["dataset_version_id"])
    for name in made.images:
        scene(version / name, SIDE, (0, 0, 20, 20))
    for index in range(made.prompts):
        scene(made.folder / sample_path(100, index), SIDE)
        scene(made.folder / sample_path(200, index), SIDE, (20, 20, 40, 40))
    return made


def scored(site, world):  # noqa: F811
    result = data(site().post(f"{RUNS}/{world.run['id']}/scores"))
    return result, {checkpoint["step"]: checkpoint["identity_score"] for checkpoint in result["checkpoints"] if checkpoint["merged_steps"] is None}


def basis_of(result):
    return {name: result[name] for name in WHOLE}


def test_the_subject_alone_is_compared_so_where_it_stands_does_not_change_the_score(site, world, cutter):  # noqa: F811
    cutter.install()

    result, scores = scored(site, world)

    assert (basis_of(result), result["identity_available"]) == (CUT, True)
    assert scores == {100: None, 200: pytest.approx(1.0)}


def test_without_a_model_whole_images_are_compared_and_the_page_is_told(site, world):  # noqa: F811
    result, scores = scored(site, world)

    assert (basis_of(result), result["identity_available"]) == (WHOLE, True)
    assert scores[100] is not None and scores[100] < scores[200]


def test_a_run_keeps_the_way_its_first_score_was_made_when_a_model_comes_or_goes(site, world, cutter):  # noqa: F811
    scored(site, world)
    cutter.install()
    assert identity.shown_basis(runs.find(world.run["id"])) == WHOLE


def test_a_run_scored_on_cut_outs_waits_for_the_model_when_it_is_removed(site, world, cutter):  # noqa: F811
    installed = cutter.install()
    identity.settle(world.run)
    installed.unlink()

    result, scores = scored(site, world)

    assert (basis_of(result), result["identity_available"]) == (CUT, False)
    assert set(scores.values()) == {None}


def test_a_run_scored_before_cut_outs_existed_stays_on_whole_images(world, cutter):  # noqa: F811
    cutter.install()
    assert identity.basis(world.run) == "cutout"

    runs.score_checkpoint(world.checkpoints[100]["id"], [], 0.8)

    assert identity.shown_basis(world.run) == WHOLE


@pytest.mark.parametrize("enough", [True, False])
def test_the_live_curve_cuts_subjects_out_only_when_the_memory_allows_it(world, cutter, monkeypatch, enough):  # noqa: F811
    cutter.install()
    free = cutouts.FREE_RAM_BYTES - (not enough)
    monkeypatch.setattr(cutouts.psutil, "virtual_memory", lambda: type("Memory", (), {"available": free}))

    assert bool(live_scores.update(world.run["id"])) is enough
    assert [point["step"] for point in live_scores.curve(world.run["id"]) if point["score"] is not None] == ([200] if enough else [])
