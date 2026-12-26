from pathlib import Path

import pytest

from backend import weights
from backend.errors import Conflict, Invalid

from .dataset_support import ADMIN, OTHER, OWNER, make_user
from .weight_support import catalogue  # noqa: F401

TYPES = {"denoiser": "diffusion_model", "text_encoder": "text_encoder", "vae": "vae"}
CHOSEN = {role: f"{role}-model" for role in TYPES}
SHAS = {role: letter * 64 for role, letter in zip(TYPES, "abc")}


@pytest.fixture
def stocked(catalogue):
    paths = {role: catalogue.add(CHOSEN[role], TYPES[role], SHAS[role], visible_to=(OWNER,)) for role in TYPES}
    return catalogue, paths


def resolve(user_id=OWNER, models=CHOSEN):
    return weights.resolve(make_user(user_id, admin=user_id == ADMIN), models)


def refused(error_class, **arguments):
    with pytest.raises(error_class) as caught:
        resolve(**arguments)
    return caught.value


def test_each_role_gives_its_model_id_its_hash_and_its_present_file(stocked):
    _, paths = stocked

    found = resolve()

    assert found == {role: {"model_id": CHOSEN[role], "sha256": SHAS[role], "path": paths[role]} for role in TYPES}
    assert all(isinstance(entry["path"], Path) for entry in found.values())


def test_an_admin_may_use_a_model_assigned_to_nobody(catalogue):
    for role in TYPES:
        catalogue.add(CHOSEN[role], TYPES[role], SHAS[role])

    assert resolve(ADMIN)["vae"]["model_id"] == CHOSEN["vae"]


@pytest.mark.parametrize("models", [
    None,
    "denoiser-model",
    {"denoiser": "a", "text_encoder": "b"},
    {"vae": "a"},
    {"denoiser": ""},
    {**CHOSEN, "lora": "d"},
    {**CHOSEN, "vae": ""},
    {**CHOSEN, "vae": 3},
])
def test_the_models_must_name_the_three_roles_or_the_denoiser_alone_with_non_empty_ids(stocked, models):
    assert refused(Invalid, models=models).code == "invalid_models"


def unknown(catalogue):
    return {**CHOSEN, "text_encoder": "no-such-model"}


def not_visible(catalogue):
    catalogue.add("hidden", "text_encoder", visible_to=(OTHER,))
    return {**CHOSEN, "text_encoder": "hidden"}


def absent(catalogue):
    catalogue.add("offline", "text_encoder", present=False, visible_to=(OWNER,))
    return {**CHOSEN, "text_encoder": "offline"}


def folder(catalogue):
    catalogue.add("folder", "text_encoder", folder=True, visible_to=(OWNER,))
    return {**CHOSEN, "text_encoder": "folder"}


def vanished(catalogue):
    catalogue.add("vanished", "text_encoder", visible_to=(OWNER,)).unlink()
    return {**CHOSEN, "text_encoder": "vanished"}


def twin(catalogue):
    catalogue.models = {"twin": catalogue.models[CHOSEN["text_encoder"]], **catalogue.models}
    catalogue.visible[OWNER].add("twin")
    return {**CHOSEN, "text_encoder": CHOSEN["text_encoder"]}


@pytest.mark.parametrize("case", [unknown, not_visible, absent, folder, vanished, twin])
def test_a_model_the_user_cannot_use_gives_one_code_that_names_the_role_and_nothing_else(stocked, case):
    catalogue, _ = stocked

    error = refused(Invalid, models=case(catalogue))

    assert error.code == "model_not_available"
    assert error.items == ("text_encoder",)
    assert "text encoder" in error.message
    assert str(catalogue.directory) not in error.message
    assert OWNER not in error.message


def test_a_model_the_server_does_not_know_is_not_available_to_an_admin_either(stocked):
    error = refused(Invalid, user_id=ADMIN, models={**CHOSEN, "vae": "no-such-model"})

    assert (error.code, error.items) == ("model_not_available", ("vae",))


def test_a_model_of_another_type_than_its_role_is_refused(stocked):
    catalogue, _ = stocked
    catalogue.add("a-lora", "lora", visible_to=(OWNER,))

    error = refused(Invalid, models={**CHOSEN, "vae": "a-lora"})

    assert error.code == "wrong_model_type"
    assert error.items == ("vae",)


def test_a_checkpoint_chosen_alone_fills_the_three_roles(stocked):
    catalogue, _ = stocked
    path = catalogue.add("whole", "checkpoint", "e" * 64, visible_to=(OWNER,))

    found = resolve(models={"denoiser": "whole"})

    assert found == {role: {"model_id": "whole", "sha256": "e" * 64, "path": path} for role in TYPES}


@pytest.mark.parametrize("models, message", [
    ({**CHOSEN, "denoiser": "whole"}, "This base model file already holds its text encoder and its VAE. Choose it alone."),
    ({"denoiser": CHOSEN["denoiser"]}, "This base model file needs a text encoder and a VAE. Choose one of each."),
    ({"denoiser": CHOSEN["vae"]}, "The model chosen as diffusion model is not a diffusion model."),
])
def test_a_base_model_chosen_with_too_many_or_too_few_files_says_what_to_choose(stocked, models, message):
    stocked[0].add("whole", "checkpoint", visible_to=(OWNER,))

    error = refused(Invalid, models=models)

    assert (error.code, error.message, error.items) == ("wrong_model_type", message, ("denoiser",))


def test_a_model_whose_hash_is_not_known_yet_is_a_conflict_to_retry(stocked):
    catalogue, _ = stocked
    catalogue.add("fresh", "diffusion_model", sha256=None, visible_to=(OWNER,))

    error = refused(Conflict, models={**CHOSEN, "denoiser": "fresh"})

    assert error.code == "model_hash_pending"
    assert error.message == "The server has not finished hashing this model file yet. Try again in a moment."


def test_locate_gives_the_present_file_of_a_model_without_a_user(stocked):
    catalogue, _ = stocked
    moved = catalogue.directory / "moved.safetensors"
    catalogue.move(CHOSEN["vae"], moved)

    assert weights.locate(CHOSEN["vae"], SHAS["vae"]) == moved


def test_locate_refuses_a_model_without_a_present_file(stocked):
    catalogue, _ = stocked
    catalogue.add("offline", "vae", present=False)

    with pytest.raises(Invalid) as caught:
        weights.locate("offline", "a" * 64)

    assert caught.value.code == "model_not_available"


def test_locate_refuses_a_model_whose_file_is_no_longer_the_one_the_run_was_created_with(stocked):
    catalogue, _ = stocked
    catalogue.models[CHOSEN["vae"]]["sha256"] = "d" * 64

    with pytest.raises(Invalid) as caught:
        weights.locate(CHOSEN["vae"], SHAS["vae"])

    assert caught.value.code == "model_changed"
    assert str(catalogue.directory) not in caught.value.message


def test_locate_accepts_a_model_the_server_is_hashing_again(stocked):
    catalogue, paths = stocked
    catalogue.models[CHOSEN["vae"]]["sha256"] = None

    assert weights.locate(CHOSEN["vae"], SHAS["vae"]) == paths["vae"]


def denoisers(catalogue, asked, user_id=OWNER):
    return weights.denoisers(make_user(user_id, admin=user_id == ADMIN), asked)


def test_the_denoisers_are_the_asked_base_models_the_user_may_use_with_their_files_and_whether_one_file_holds_all(catalogue):
    first = catalogue.add("first", "diffusion_model", visible_to=(OWNER,))
    second = catalogue.add("second", "diffusion_model", visible_to=(OWNER,))
    whole = catalogue.add("whole", "checkpoint", visible_to=(OWNER,))
    catalogue.add("unasked", "diffusion_model", visible_to=(OWNER,))
    catalogue.add("encoder", "text_encoder", visible_to=(OWNER,))
    catalogue.add("hidden", "diffusion_model", visible_to=(OTHER,))
    catalogue.add("offline", "diffusion_model", present=False, visible_to=(OWNER,))
    catalogue.add("vanished", "diffusion_model", visible_to=(OWNER,)).unlink()

    asked = ["second", "no-such-model", "encoder", "hidden", "offline", "vanished", "first", "whole"]

    assert denoisers(catalogue, asked) == [("second", second, False), ("first", first, False), ("whole", whole, True)]


def test_an_admin_is_offered_a_denoiser_assigned_to_nobody(catalogue):
    path = catalogue.add("loose", "diffusion_model")

    assert denoisers(catalogue, ["loose"], ADMIN) == [("loose", path, False)]
    assert denoisers(catalogue, ["loose"]) == []


def test_the_file_of_a_model_is_named_as_the_server_holds_it_and_no_model_asks_the_server_nothing(stocked, monkeypatch):
    from src.plugin_api import models

    catalogue, paths = stocked
    named = weights.file_name(CHOSEN["vae"])
    unknown = weights.file_name("unknown-model")
    monkeypatch.setattr(models, "resolve_model_file", lambda model_id: pytest.fail("the server was asked about no model"))

    assert (named, unknown, weights.file_name(None)) == (paths["vae"].name, None, None)
