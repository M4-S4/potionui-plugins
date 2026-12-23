import logging
from dataclasses import replace

import pytest
from backend import export, load_test, runs
from backend.errors import Conflict, Forbidden, NotFound
from backend.monitor import LOGGER
from engine.families import get

from .dataset_support import ADMIN, OTHER, OWNER, make_user
from .result_support import PENDING, finished, generations  # noqa: F401
from .test_export import MODEL_ID, NAME, OTHER_STEP, SECOND_MODEL_ID, STEP, TRIGGER, models  # noqa: F401
from .test_run_config import DATASET, FOUND
from .weight_support import catalogue  # noqa: F401

SECRET = "/srv/models/secret.safetensors"


@pytest.fixture
def world(finished, models):
    return finished()


@pytest.fixture
def exported(world):
    export.export(make_user(OWNER), world.run["id"], world.checkpoints[STEP]["id"], NAME)
    return world


def start(world, user_id=OWNER):
    return load_test.start(make_user(user_id, admin=user_id == ADMIN), world.run["id"])


async def refusal(kind, world, user_id=OWNER):
    with pytest.raises(kind) as caught:
        await start(world, user_id)
    return caught.value


def stored(world):
    return runs.find(world.run["id"])["load_test_generation_id"]


async def test_a_load_test_submits_the_recipe_of_the_family_with_the_base_models_the_exported_lora_and_the_dataset_words(exported, generations):
    answer = await start(exported)

    recipe = get("moss_image").load_test
    [(user_id, request)] = generations.submitted
    assert user_id == OWNER
    assert (request["preset_id"], request["mode"]) == (recipe.preset_id, recipe.mode)
    assert request["form_data"] == recipe.form_data(**{role: entry["model_id"] for role, entry in FOUND.items()}, lora=MODEL_ID)
    assert request["prompt"].startswith(f"{TRIGGER} {DATASET['class_word']}")
    assert request["prompt"] != f"{TRIGGER} {DATASET['class_word']}"
    assert answer == {"generation_id": "generation-1", "status": PENDING}
    assert stored(exported) == "generation-1"


@pytest.mark.parametrize("status", ["pending", "running"])
async def test_a_second_start_gives_back_the_test_that_waits_or_runs_and_submits_nothing(exported, generations, status):
    first = await start(exported)
    generations.states[first["generation_id"]] = (OWNER, status)

    second = await start(exported)

    assert second == {"generation_id": first["generation_id"], "status": status}
    assert len(generations.submitted) == 1


async def test_two_starts_that_cross_each_other_ask_for_one_generation(exported):
    run = runs.find(exported.run["id"])

    assert load_test.request_for(run, None)[1] == load_test.request_for(run, None)[1]


@pytest.mark.parametrize("status", ["completed", "failed", "cancelled", None])
async def test_a_test_that_ended_or_is_gone_is_started_again_under_another_key(exported, generations, status):
    first = await start(exported)
    if status is None:
        del generations.states[first["generation_id"]]
    else:
        generations.states[first["generation_id"]] = (OWNER, status)

    second = await start(exported)
    third = await start(exported)

    assert second["generation_id"] != first["generation_id"] and third == second
    assert len({request["idempotency_key"] for _, request in generations.submitted}) == 2
    assert stored(exported) == second["generation_id"]


async def test_a_new_export_starts_a_new_test_of_the_new_file_under_another_key(exported, generations, models):
    first = await start(exported)
    generations.states[first["generation_id"]] = (OWNER, "completed")
    models.outcome = {"model_id": SECOND_MODEL_ID}
    export.export(make_user(OWNER), exported.run["id"], exported.checkpoints[OTHER_STEP]["id"], NAME)

    second = await start(exported)

    assert second["generation_id"] != first["generation_id"]
    [_, (_, request)] = generations.submitted
    assert request["form_data"] == get("moss_image").load_test.form_data(
        **{role: entry["model_id"] for role, entry in FOUND.items()}, lora=SECOND_MODEL_ID,
    )
    assert len({request["idempotency_key"] for _, request in generations.submitted}) == 2


async def test_two_runs_are_load_tested_under_different_keys(finished, models, generations):
    for owner in (OWNER, OTHER):
        world = finished(owner)
        export.export(make_user(owner), world.run["id"], world.checkpoints[STEP]["id"], NAME)
        await start(world, owner)

    assert len({request["idempotency_key"] for _, request in generations.submitted}) == 2


@pytest.mark.parametrize("target", [None, runs.EXPORTING, runs.CANCELLED])
async def test_a_run_whose_lora_was_not_exported_cannot_be_load_tested(world, generations, target):
    if target is not None:
        runs.transition(world.run["id"], target)

    error = await refusal(Conflict, world)

    assert error.code == "run_not_exported"
    assert generations.submitted == [] and stored(world) is None


async def test_another_user_cannot_load_test_a_run_and_an_admin_starts_it_as_themselves(exported, generations):
    error = await refusal(NotFound, exported, OTHER)
    await start(exported, ADMIN)

    assert error.code == "run_not_found"
    assert [user_id for user_id, _ in generations.submitted] == [ADMIN]


async def test_a_preset_the_user_is_not_offered_is_forbidden_and_named_and_nothing_is_stored(exported, generations):
    generations.error = PermissionError("Preset '01M52YQH5XRAH60J82RY5NTM2V' is not available to this user")

    error = await refusal(Forbidden, exported)

    assert error.code == "load_test_preset_not_available"
    assert "MOSS-Image" in error.message and "01M52YQH5XRAH60J82RY5NTM2V" not in error.message
    assert stored(exported) is None


def binding_error():
    from src.plugin_api import generation

    return generation.FormBindingError(["steps: must be at most 100"])


def missing_form():
    from src.plugin_api import generation

    return generation.FormNotFoundException("01M52YQH5XRAH60J82RY5NTM2V", "txt2img")


@pytest.mark.parametrize("make_error", [binding_error, missing_form])
async def test_a_form_the_core_refuses_comes_through_with_what_the_core_said(exported, generations, make_error):
    generations.error = make_error()

    error = await refusal(Conflict, exported)

    assert error.code == "load_test_refused"
    assert error.message.endswith(str(generations.error))
    assert stored(exported) is None


@pytest.mark.parametrize("failure", [RuntimeError(SECRET), ValueError(SECRET), KeyError(SECRET)])
async def test_any_other_failure_of_the_submission_is_logged_and_answered_with_a_fixed_text(exported, generations, caplog, failure):
    generations.error = failure

    with caplog.at_level(logging.ERROR, logger=LOGGER.name):
        error = await refusal(Conflict, exported)

    assert error.code == "load_test_not_started"
    assert SECRET not in error.message
    assert [record.exc_info[0] for record in caplog.records if record.name == LOGGER.name] == [type(failure)]
    assert stored(exported) is None


def test_a_run_without_a_load_test_has_no_load_test_state(exported, generations):
    assert load_test.state(make_user(OWNER), runs.find(exported.run["id"])) is None


async def test_the_state_of_a_load_test_is_the_status_the_server_gives_its_generation(exported, generations):
    started = await start(exported)
    generations.states[started["generation_id"]] = (OWNER, "completed")

    state = load_test.state(make_user(OWNER), runs.find(exported.run["id"]))

    assert state == {"generation_id": started["generation_id"], "status": "completed"}


async def test_a_load_test_whose_generation_is_gone_or_hidden_is_unknown(exported, generations):
    started = await start(exported)
    run = runs.find(exported.run["id"])

    hidden = load_test.state(make_user(OTHER), run)
    del generations.states[started["generation_id"]]
    gone = load_test.state(make_user(OWNER), run)

    assert hidden == gone == {"generation_id": started["generation_id"], "status": "unknown"}


DISTILLED = "distilled-id"
DISTILLED_SHA = "d" * 64
DISTILLED_FILE = "distilled.safetensors"


@pytest.fixture
def drawn_with_another_model(exported, monkeypatch):
    recipe = replace(get("moss_image").load_test, denoiser_sha256=DISTILLED_SHA, denoiser_file=DISTILLED_FILE)
    monkeypatch.setattr(get("moss_image"), "load_test", recipe, raising=False)
    return exported


async def test_a_family_whose_preset_runs_another_model_is_tested_with_that_model_and_the_companions_of_the_run(
    drawn_with_another_model, generations, catalogue,  # noqa: F811
):
    catalogue.add(DISTILLED, "diffusion_model", DISTILLED_SHA, visible_to=(OWNER,))

    await start(drawn_with_another_model)

    [(_, request)] = generations.submitted
    expected = {role: entry["model_id"] for role, entry in FOUND.items()} | {"denoiser": DISTILLED}
    assert request["form_data"] == get("moss_image").load_test.form_data(**expected, lora=MODEL_ID)


@pytest.mark.parametrize("model_type, visible_to", [(None, ()), ("lora", (OWNER,)), ("diffusion_model", (OTHER,))])
async def test_without_that_model_for_this_user_the_test_is_refused_naming_its_file(
    drawn_with_another_model, generations, catalogue, model_type, visible_to,  # noqa: F811
):
    if model_type:
        catalogue.add(DISTILLED, model_type, DISTILLED_SHA, visible_to=visible_to)

    error = await refusal(Conflict, drawn_with_another_model)

    assert error.code == "load_test_model_missing" and DISTILLED_FILE in error.message
    assert generations.submitted == [] and stored(drawn_with_another_model) is None
