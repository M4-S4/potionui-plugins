from pathlib import Path

import pytest

from backend import routes_results, runs
from backend.errors import NotFound

from .dataset_support import ADMIN, OTHER, OWNER, make_user
from .result_support import PENDING, faces, finished, generations, sample_name, sample_path  # noqa: F401
from .run_support import at
from .test_export import FIRST_FILE, MODEL_ID, NAME, SECOND_FILE, SECOND_MODEL_ID, SECOND_NAME, STEP, TRIGGER, models  # noqa: F401
from .test_routes_runs import RUNS, VIEW_KEYS, data, published, refused, site, stops  # noqa: F401
from .weight_support import catalogue  # noqa: F401

RESULT_KEYS = VIEW_KEYS | {"checkpoints", "load_test", "file", "render", "extension", "base_model", "person_leak_before", "start_samples"}
CHECKPOINT_KEYS = {"id", "step", "samples", "identity_score", "identity_margin", "person_leak", "merged_steps", "exportable", "bytes"}
PNG = "image/png"
LARGE = 10


@pytest.fixture
def world(finished, models, faces):
    world = finished()
    first, second, _ = world.images
    faces.show(first, (LARGE, (1.0, 0.0)))
    faces.show(second, (LARGE, (1.0, 0.0)))
    faces.show(sample_name(100, 0), (LARGE, (0.0, 1.0)))
    faces.show(sample_name(STEP, 0), (LARGE, (1.0, 0.0)))
    return world


def url(world, tail):
    return f"{RUNS}/{world.run['id']}/{tail}"


def scores(result):
    return {checkpoint["step"]: checkpoint["identity_score"] for checkpoint in steps_of(result)}


def steps_of(result):
    return [checkpoint for checkpoint in result["checkpoints"] if checkpoint["merged_steps"] is None]


def merged_of(result):
    return [checkpoint for checkpoint in result["checkpoints"] if checkpoint["merged_steps"] is not None]


def listed(world, step, scores=()):
    seeds = world.run["config"]["samples"]["seeds"]
    found = dict(enumerate(scores))
    return [
        {"path": sample_path(step, index), "prompt_index": index, "seed": seeds[index], "score": found.get(index)}
        for index in range(world.prompts)
    ]


def test_the_result_of_a_finished_run_gives_the_run_and_its_checkpoints_with_their_samples_before_any_score(site, world):
    result = data(site().get(url(world, "result")))

    assert set(result) == RESULT_KEYS
    assert (result["id"], result["state"], result["load_test"]) == (world.run["id"], runs.SELECTING, None)
    assert [set(checkpoint) for checkpoint in result["checkpoints"]] == [CHECKPOINT_KEYS] * 2
    assert [(checkpoint["step"], checkpoint["identity_score"]) for checkpoint in result["checkpoints"]] == [(100, None), (STEP, None)]
    assert [checkpoint["samples"] for checkpoint in result["checkpoints"]] == [listed(world, 100), listed(world, STEP)]


def test_the_result_lists_the_samples_drawn_before_training_in_the_order_of_their_prompts(site, world):
    assert data(site().get(url(world, "result")))["start_samples"] == []
    for index in reversed(range(world.prompts)):
        (world.folder / sample_path(0, index)).write_bytes(b"png")

    expected = [{name: sample[name] for name in ("path", "prompt_index", "seed")} for sample in listed(world, 0)]

    assert data(site().get(url(world, "result")))["start_samples"] == expected


@pytest.mark.parametrize("state", [runs.QUEUED, runs.TRAINING, runs.INTERRUPTED, runs.FAILED, runs.CANCELLED])
def test_a_run_that_has_not_finished_training_has_no_result(site, trainers, state):
    run = at(state)

    for response in (site().get(f"{RUNS}/{run['id']}/result"), site().post(f"{RUNS}/{run['id']}/scores")):
        refused(response, 409, "run_not_finished")


def test_scoring_computes_the_missing_identity_scores_and_answers_the_result(site, world, faces):
    result = data(site().post(url(world, "scores")))

    assert set(result) == RESULT_KEYS | {"identity_available", "score_problem", "likeness", "whole_images"}
    assert (result["likeness"], result["whole_images"]) == ("face", False)
    assert result["identity_available"] is True
    assert scores(result) == {100: pytest.approx(0.0), STEP: pytest.approx(1.0)}
    assert steps_of(result)[1]["samples"] == listed(world, STEP, [pytest.approx(1.0)])
    assert data(site().get(url(world, "result")))["checkpoints"] == result["checkpoints"]


def test_a_style_run_is_scored_by_the_similarity_of_whole_sample_images_to_the_dataset_images(site, finished, models, faces, monkeypatch):
    from src.plugin_api import media

    world = finished(recipe="style")
    first, second, _ = world.images
    looks = {first: [1.0, 0.0], second: [1.0, 0.0], sample_name(100, 0): [0.0, 1.0], sample_name(STEP, 0): [2.0, 0.0]}
    embedder = {"available": True}
    monkeypatch.setattr(media, "image_embedder", lambda: {"model": "fake", **embedder})
    monkeypatch.setattr(media, "embed_images", lambda images: [looks.get(Path(image).name, [0.0, 0.0]) for image in images])

    result = data(site().post(url(world, "scores")))

    assert (result["likeness"], result["identity_available"]) == ("image", True)
    assert scores(result) == {100: pytest.approx(0.0), STEP: pytest.approx(1.0)}
    assert faces.detected == []
    embedder["available"] = False
    assert data(site().post(url(world, "scores")))["identity_available"] is False


def test_the_face_models_of_the_scoring_count_as_the_plugin_own_use_of_the_card(site, world, faces, monkeypatch):
    from src.plugin_api import media

    from backend import gpu_guard

    seen = []
    real_embed = media.embed_faces
    monkeypatch.setattr(media, "embed_faces", lambda *arguments: seen.append(gpu_guard.OWN) or real_embed(*arguments))
    site().post(url(world, "scores"))

    assert seen and set(seen) == {1}
    assert gpu_guard.OWN == 0


def test_scoring_a_selecting_run_also_adds_the_merged_checkpoint_of_its_last_steps_with_no_sample_and_no_score(site, world, faces):
    before = data(site().get(url(world, "result")))

    result = data(site().post(url(world, "scores")))

    assert merged_of(before) == []
    [merged] = merged_of(result)
    assert set(merged) == CHECKPOINT_KEYS
    assert (merged["step"], merged["merged_steps"], merged["samples"], merged["identity_score"]) == (STEP, [100, STEP], [], None)
    assert data(site().post(url(world, "scores")))["checkpoints"] == result["checkpoints"]


@pytest.mark.parametrize("missing", ["face_detector", "face_embedder"])
def test_without_the_face_models_scoring_computes_nothing_and_says_so(site, world, faces, monkeypatch, missing):
    from src.plugin_api import media

    monkeypatch.setattr(media, missing, lambda: {"model": "fake", "available": False})

    result = data(site().post(url(world, "scores")))

    assert result["identity_available"] is False
    assert [checkpoint["samples"] for checkpoint in steps_of(result)] == [listed(world, 100), listed(world, STEP)]
    assert [checkpoint["identity_score"] for checkpoint in steps_of(result)] == [None, None]
    assert [checkpoint["merged_steps"] for checkpoint in merged_of(result)] == [[100, STEP]]
    assert faces.detected == []


def test_a_user_scores_then_exports_the_best_checkpoint_and_the_run_is_done(site, world, models, published):
    best = max(steps_of(data(site().post(url(world, "scores")))), key=lambda checkpoint: checkpoint["identity_score"])

    answer = data(site().post(url(world, "export"), json={"checkpoint_id": best["id"], "name": NAME}))

    assert set(answer) == VIEW_KEYS | {"file", "base_model_tagged"}
    assert (answer["state"], answer["chosen_checkpoint_id"], answer["output_model_id"]) == (runs.DONE, best["id"], MODEL_ID)
    assert (answer["file"], answer["base_model_tagged"]) == (FIRST_FILE, False)
    assert (models.folder / FIRST_FILE).is_file()
    assert models.updated == [(MODEL_ID, {"triggers": [TRIGGER]})]
    assert [call[0]["state"] for call in published.calls] == [runs.DONE]
    assert data(site().get(url(world, "result")))["state"] == runs.DONE


def test_a_user_exports_a_second_checkpoint_after_the_first_export_and_the_result_follows_it(site, world, models, published):
    data(site().post(url(world, "export"), json={"checkpoint_id": world.checkpoints[STEP]["id"], "name": NAME}))
    models.outcome = {"model_id": SECOND_MODEL_ID}

    answer = data(site().post(url(world, "export"), json={"checkpoint_id": world.checkpoints[100]["id"], "name": SECOND_NAME}))

    assert (answer["state"], answer["chosen_checkpoint_id"], answer["output_model_id"], answer["file"]) == (
        runs.DONE, world.checkpoints[100]["id"], SECOND_MODEL_ID, SECOND_FILE,
    )
    assert [call[0]["state"] for call in published.calls] == [runs.DONE, runs.DONE]
    assert data(site().get(url(world, "result")))["chosen_checkpoint_id"] == world.checkpoints[100]["id"]


def test_only_the_checkpoints_whose_files_are_still_there_are_exportable(site, world):
    data(site().post(url(world, "scores")))
    before = data(site().get(url(world, "result")))
    data(site().post(url(world, "export"), json={"checkpoint_id": world.checkpoints[STEP]["id"], "name": NAME}))
    data(site().post(url(world, "purge")))

    after = data(site().get(url(world, "result")))

    assert [checkpoint["exportable"] for checkpoint in before["checkpoints"]] == [True, True, True]
    assert {checkpoint["step"]: checkpoint["exportable"] for checkpoint in steps_of(after)} == {100: False, STEP: True}
    assert [checkpoint["exportable"] for checkpoint in merged_of(after)] == [False]


def test_the_result_of_an_exported_run_names_the_file_the_server_holds_for_its_model(site, world, models, catalogue):
    checkpoint_id = world.checkpoints[STEP]["id"]
    data(site().post(url(world, "export"), json={"checkpoint_id": checkpoint_id, "name": NAME}))
    lost = data(site().get(url(world, "result")))
    catalogue.models[MODEL_ID] = {"path": models.folder / FIRST_FILE, "model_type": "lora", "sha256": "b" * 64, "folder": False}

    found = data(site().get(url(world, "result")))

    assert set(found) == RESULT_KEYS and (lost["file"], found["file"]) == (None, FIRST_FILE)


def test_the_result_of_a_run_that_was_not_exported_names_no_file(site, world):
    assert data(site().get(url(world, "result")))["file"] is None


def test_a_refused_export_comes_through_with_its_code_and_publishes_nothing(site, world, published):
    checkpoint_id = world.checkpoints[STEP]["id"]

    refused(site().post(url(world, "export"), json={"checkpoint_id": checkpoint_id, "name": "!!!"}), 400, "invalid_name")
    refused(site().post(url(world, "export"), json={"checkpoint_id": "unknown", "name": NAME}), 404, "checkpoint_not_found")
    assert site().post(url(world, "export"), json={"checkpoint_id": checkpoint_id, "name": NAME, "x": 1}).status_code == 422
    assert published.calls == []


def test_a_sample_is_served_as_a_png_to_its_owner_and_an_admin(site, world):
    expected = (world.folder / sample_path(STEP, 0)).read_bytes()

    for user_id in (OWNER, ADMIN):
        response = site(user_id).get(url(world, f"samples/{sample_name(STEP, 0)}"))
        assert response.status_code == 200
        assert response.headers["content-type"] == PNG
        assert response.content == expected


@pytest.mark.parametrize("name", ["missing.png", "...", "%2E%2E", "..%2Fconfig.yaml", "%2E%2E%5Cconfig.yaml"])
def test_a_name_that_is_not_a_sample_file_of_the_run_is_not_found(site, world, name):
    assert site().get(url(world, f"samples/{name}")).status_code == 404


@pytest.mark.parametrize("name", ["", ".", "..", "../config.yaml", "..\\config.yaml", f"../samples/{sample_name(STEP, 0)}"])
def test_a_name_that_leaves_the_samples_folder_is_not_a_sample(world, name):
    with pytest.raises(NotFound) as caught:
        routes_results.sample_file(make_user(OWNER), world.run["id"], name)

    assert caught.value.code == "sample_not_found"


def test_a_folder_inside_the_samples_is_not_a_sample(site, world):
    (world.folder / "samples" / "nested").mkdir()

    refused(site().get(url(world, "samples/nested")), 404, "sample_not_found")


def test_another_user_cannot_reach_the_result_of_a_run(site, world, faces, models):
    checkpoint_id = world.checkpoints[STEP]["id"]

    for response in (
        site(OTHER).get(url(world, "result")),
        site(OTHER).post(url(world, "scores")),
        site(OTHER).post(url(world, "export"), json={"checkpoint_id": checkpoint_id, "name": NAME}),
        site(OTHER).get(url(world, f"samples/{sample_name(STEP, 0)}")),
    ):
        refused(response, 404, "run_not_found")
    assert faces.detected == [] and models.indexed == []


def test_a_user_reads_what_a_cleanup_would_free_then_frees_it_once_the_run_is_exported(site, world):
    checkpoint_id = world.checkpoints[STEP]["id"]
    refused(site().get(url(world, "purge")), 409, "run_not_final")
    refused(site().post(url(world, "purge")), 409, "run_not_final")
    data(site().post(url(world, "export"), json={"checkpoint_id": checkpoint_id, "name": NAME}))

    announced = data(site().get(url(world, "purge")))
    freed = data(site().post(url(world, "purge")))

    assert announced == freed and freed["bytes"] > 0
    assert data(site().get(url(world, "purge"))) == {"bytes": 0}
    assert sorted(path.name for path in (world.folder / "checkpoints").iterdir()) == [world.checkpoints[STEP]["path"].split("/")[1]]


def test_another_user_can_neither_read_nor_run_the_cleanup_of_a_run(site, world):
    runs.transition(world.run["id"], runs.CANCELLED)

    refused(site(OTHER).get(url(world, "purge")), 404, "run_not_found")
    refused(site(OTHER).post(url(world, "purge")), 404, "run_not_found")
    assert list((world.folder / "checkpoints").iterdir()) != []


def test_a_user_exports_a_run_then_starts_a_load_test_that_the_result_shows(site, world, generations):
    data(site().post(url(world, "export"), json={"checkpoint_id": world.checkpoints[STEP]["id"], "name": NAME}))

    started = data(site().post(url(world, "load-test")))
    again = data(site().post(url(world, "load-test")))
    generations.states[started["generation_id"]] = (OWNER, "running")

    assert started == again == {"generation_id": started["generation_id"], "status": PENDING}
    assert [request["form_data"]["loras"][0]["model"] for _, request in generations.submitted] == [f"model:{MODEL_ID}"]
    assert data(site().get(url(world, "result")))["load_test"] == {"generation_id": started["generation_id"], "status": "running"}


def test_a_load_test_of_a_run_not_exported_or_of_another_user_is_refused_and_submits_nothing(site, world, generations):
    refused(site().post(url(world, "load-test")), 409, "run_not_exported")
    refused(site(OTHER).post(url(world, "load-test")), 404, "run_not_found")
    assert generations.submitted == []


def test_a_load_test_refused_by_the_server_comes_through_with_its_code(site, world, generations):
    data(site().post(url(world, "export"), json={"checkpoint_id": world.checkpoints[STEP]["id"], "name": NAME}))
    generations.error = PermissionError("not offered")

    refused(site().post(url(world, "load-test")), 403, "load_test_preset_not_available")
    assert data(site().get(url(world, "result")))["load_test"] is None


def test_a_merged_checkpoint_removed_by_the_cleanup_stays_listed_as_merged(site, world):
    data(site().post(url(world, "scores")))
    data(site().post(url(world, "export"), json={"checkpoint_id": world.checkpoints[STEP]["id"], "name": NAME}))
    data(site().post(url(world, "purge")))

    result = data(site().get(url(world, "result")))

    assert [(checkpoint["step"], checkpoint["merged_steps"], checkpoint["samples"]) for checkpoint in merged_of(result)] == [(STEP, [100, STEP], [])]
    assert [checkpoint["samples"] for checkpoint in steps_of(result)] == [listed(world, 100, [pytest.approx(0.0)]), listed(world, STEP, [pytest.approx(1.0)])]


def test_a_user_merges_two_checkpoints_and_the_result_lists_the_new_merge(site, world):
    data(site().post(url(world, "scores")))
    chosen = [world.checkpoints[100]["id"], world.checkpoints[STEP]["id"]]

    result = data(site().post(url(world, "merges"), json={"checkpoint_ids": chosen}))

    assert set(result) == RESULT_KEYS
    assert [checkpoint["merged_steps"] for checkpoint in merged_of(result)] == [[100, STEP]]
    assert data(site().post(url(world, "merges"), json={"checkpoint_ids": chosen}))["checkpoints"] == result["checkpoints"]


def test_a_refused_merge_comes_through_with_its_code(site, world):
    refused(site().post(url(world, "merges"), json={"checkpoint_ids": [world.checkpoints[100]["id"]]}), 400, "merge_needs_two")
    refused(site().post(url(world, "merges"), json={"checkpoint_ids": ["unknown", world.checkpoints[100]["id"]]}), 404, "checkpoint_not_found")


def test_a_user_deletes_checkpoints_and_the_result_keeps_their_rows_without_a_file(site, world):
    data(site().post(url(world, "scores")))
    before = data(site().get(url(world, "result")))["checkpoints"]
    chosen = [world.checkpoints[100]["id"]]
    size = next(checkpoint["bytes"] for checkpoint in before if checkpoint["id"] in chosen)

    result = data(site().post(url(world, "checkpoints/delete"), json={"checkpoint_ids": chosen}))

    assert set(result) == RESULT_KEYS | {"freed_bytes"} and result["freed_bytes"] == size > 0
    gone = {"exportable": False, "bytes": 0}
    assert result["checkpoints"] == [{**checkpoint, **(gone if checkpoint["id"] in chosen else {})} for checkpoint in before]
    refused(site().post(url(world, "checkpoints/delete"), json={"checkpoint_ids": chosen}), 409, "checkpoint_file_missing")


FINISHED = f"{RUNS.rsplit('/', 1)[0]}/finished"
DATASET_KEYS = {"id", "name", "recipe", "trigger_word", "class_word", "cover"}


def test_the_finished_trainings_list_the_runs_to_export_first_then_the_exported_ones_newest_first(site, world):
    done = at(runs.DONE)
    selecting = at(runs.SELECTING)
    exporting = at(runs.EXPORTING)
    for state in (runs.QUEUED, runs.TRAINING, runs.INTERRUPTED, runs.FAILED, runs.CANCELLED):
        at(state)

    answer = data(site().get(FINISHED))

    assert answer["total"] == 4
    assert [run["id"] for run in answer["runs"]] == [exporting["id"], selecting["id"], world.run["id"], done["id"]]
    assert all(set(run) == VIEW_KEYS | {"dataset", "base_model"} for run in answer["runs"])


def test_a_finished_training_names_its_dataset_with_its_cover_or_none_once_the_dataset_is_gone(site, world):
    at(runs.DONE)

    first, gone = data(site().get(FINISHED))["runs"]

    assert set(first["dataset"]) == DATASET_KEYS
    assert (first["dataset"]["name"], first["dataset"]["trigger_word"], first["dataset"]["class_word"]) == ("Portraits", "zxq", "woman")
    assert first["dataset"]["cover"] is not None
    assert gone["dataset"] is None


def test_a_finished_training_names_the_family_and_the_file_it_was_trained_on_and_the_family_alone_once_the_file_is_gone(site, world, catalogue):  # noqa: F811
    def trained_on():
        return data(site().get(FINISHED))["runs"][0]["base_model"]

    path = catalogue.models[world.run["base_model_id"]]["path"]

    assert trained_on() == {"family": "MOSS-Image", "file": path.name, "file_size": path.stat().st_size}

    del catalogue.models[world.run["base_model_id"]]

    assert trained_on() == {"family": "MOSS-Image", "file": None, "file_size": None}


def test_the_finished_trainings_show_the_last_five_unless_all_are_asked(site, trainers):
    made = [at(runs.DONE) for _ in range(7)]

    five = data(site().get(FINISHED))
    every = data(site().get(FINISHED, params={"all": "true"}))

    assert (five["total"], [run["id"] for run in five["runs"]]) == (7, [run["id"] for run in made[::-1][:5]])
    assert [run["id"] for run in every["runs"]] == [run["id"] for run in made[::-1]]


def test_the_finished_trainings_of_one_dataset_leave_out_the_others(site, world):
    at(runs.DONE)
    dataset_id = data(site().get(url(world, "result")))["dataset_id"]

    own = data(site().get(FINISHED, params={"dataset_id": dataset_id}))
    other = data(site().get(FINISHED, params={"dataset_id": "nope"}))

    assert (own["total"], [run["id"] for run in own["runs"]]) == (1, [world.run["id"]])
    assert own["runs"][0]["dataset"]["id"] == dataset_id
    assert other == {"total": 0, "runs": []}


def test_another_user_sees_none_of_the_finished_trainings_of_a_user(site, world):
    assert data(site(OTHER).get(FINISHED)) == {"total": 0, "runs": []}


@pytest.mark.parametrize("body, refine", [(None, False), ({}, False), ({"refine": False}, False), ({"refine": True}, True)])
def test_drawing_samples_refines_the_score_only_when_asked(site, world, monkeypatch, body, refine):
    from backend import renders

    asked = []
    monkeypatch.setattr(renders, "start", lambda user, run_id, checkpoint_id, now, refine=False: asked.append((checkpoint_id, refine)))
    checkpoint_id = world.checkpoints[STEP]["id"]

    data(site().post(url(world, f"checkpoints/{checkpoint_id}/samples"), **({} if body is None else {"json": body})))

    assert asked == [(checkpoint_id, refine)]


def test_drawing_samples_refuses_an_unknown_field(site, world):
    response = site().post(url(world, f"checkpoints/{world.checkpoints[STEP]['id']}/samples"), json={"extra": 50})

    assert response.status_code == 422


def test_the_margin_of_a_checkpoint_comes_from_the_scores_of_its_images(site, world):
    from backend import identity

    result = data(site().post(url(world, "scores")))

    assert [checkpoint["identity_margin"] for checkpoint in steps_of(result)] == [
        pytest.approx(identity.margin([sample["score"] for sample in checkpoint["samples"]])) for checkpoint in steps_of(result)
    ]
    assert all(checkpoint["identity_margin"] > 0 for checkpoint in steps_of(result))
    assert [checkpoint["identity_margin"] for checkpoint in merged_of(result)] == [None]


def test_the_list_of_runs_names_the_dataset_of_each_run_or_none_once_the_dataset_is_gone(site, world):
    gone = at(runs.DONE)

    listed = {run["id"]: run["dataset"] for run in data(site().get(RUNS))}

    assert set(listed[world.run["id"]]) == DATASET_KEYS
    assert listed[world.run["id"]]["name"] == "Portraits"
    assert listed[gone["id"]] is None
