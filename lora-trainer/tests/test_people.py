import pytest
from backend import cutouts, paths, people

from .dataset_support import OWNER, make_user
from .result_support import faces, finished, sample_name  # noqa: F401
from .test_routes_results import data, url
from .test_routes_runs import published, site, stops  # noqa: F401
from .weight_support import catalogue  # noqa: F401

FACE = 10
WEARER, STRANGER = (1.0, 0.0), (0.0, 1.0)
BETWEEN = (0.6, 0.8)


@pytest.fixture
def worn(finished, faces, monkeypatch):  # noqa: F811
    from src.plugin_api import media

    world = finished(recipe="clothing", steps=(0, 100, 200))
    monkeypatch.setattr(media, "image_embedder", lambda: {"model": "fake", "available": False})
    monkeypatch.setattr(cutouts, "model_file", lambda: None)
    faces.show(world.images[0], (FACE, WEARER))
    faces.show(sample_name(0, 0), (FACE, STRANGER))
    faces.show(sample_name(100, 0), (FACE, BETWEEN))
    faces.show(sample_name(200, 0), (FACE, WEARER))
    return world


def leaks(result):
    return {checkpoint["step"]: checkpoint["person_leak"] for checkpoint in result["checkpoints"] if checkpoint["merged_steps"] is None}


def test_the_people_of_the_dataset_are_looked_for_in_the_samples_even_without_a_likeness_score(site, worn):  # noqa: F811
    result = data(site().post(url(worn, "scores")))

    assert (result["identity_available"], result["people_available"]) == (False, True)
    assert leaks(result) == {0: pytest.approx(0.0), 100: pytest.approx(0.6), 200: pytest.approx(1.0)}
    assert result["person_leak_before"] == pytest.approx(0.0)


def test_only_samples_not_read_yet_are_read(site, worn, faces):  # noqa: F811
    site().post(url(worn, "scores"))
    faces.detected.clear()
    first = data(site().post(url(worn, "scores")))
    assert faces.detected == []

    extra = sample_name(200, worn.prompts)
    (worn.folder / "samples" / extra).write_bytes((worn.folder / "samples" / sample_name(200, 0)).read_bytes())
    faces.show(extra, (FACE, STRANGER))
    again = data(site().post(url(worn, "scores")))

    assert faces.detected[-1] == [extra]
    assert (leaks(first)[200], leaks(again)[200]) == (pytest.approx(1.0), pytest.approx(0.5))


def test_the_closest_person_of_the_dataset_counts(worn, faces):  # noqa: F811
    faces.show(worn.images[1], (FACE, STRANGER))
    people.update(worn.run)

    assert people.leak(worn.run, [{"path": f"samples/{sample_name(100, 0)}"}]) == pytest.approx(0.8)


def test_a_dataset_without_a_face_leaks_nobody(worn, faces):  # noqa: F811
    faces.show(worn.images[0])
    people.update(worn.run)

    assert people.before(worn.run) is None
    assert people.leak(worn.run, [{"path": f"samples/{sample_name(200, 0)}"}]) is None


def test_without_the_face_models_nothing_is_read_and_the_result_says_so(site, worn, faces):  # noqa: F811
    faces.available = False
    result = data(site().post(url(worn, "scores")))

    assert result["people_available"] is False
    assert set(leaks(result).values()) == {None}
    assert not (paths.run_folder(worn.run["id"]) / people.LEAK_FILE).exists()


def test_a_type_that_does_not_show_people_is_not_searched_for_them(site, finished, faces):  # noqa: F811
    world = finished()
    result = data(site().post(url(world, "scores")))

    assert "people_available" not in result
    assert not (world.folder / people.LEAK_FILE).exists()
