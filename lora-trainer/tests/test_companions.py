from types import SimpleNamespace

import pytest
from backend import companions

from .dataset_support import ADMIN, OWNER, make_user
from .weight_support import catalogue  # noqa: F401

TE_SHA, VAE_SHA, OTHER_SHA = "A" * 64, "b" * 64, "c" * 64
FIELDS = {"text_encoder": "text_encoder", "vae": "vae"}
MODE = "txt2img"


def field(name, recommendations=None, children=None):
    configuration = None if recommendations is None else {"recommendations": recommendations}
    return SimpleNamespace(name=name, configuration=configuration, children=children)


def template(*fields, mode=MODE):
    return SimpleNamespace(modes={mode: SimpleNamespace(forms=[SimpleNamespace(fields=list(fields))])})


SHIPPED = template(
    field("prompt"),
    field("models", children=[
        field("text_encoder", [{"name": "encoder.safetensors", "sha256": TE_SHA, "size": "9 GB"}]),
        field("vae", [{"name": "ae.safetensors", "sha256": VAE_SHA}, {"name": "no-hash.safetensors"}]),
    ]),
)


def test_the_recommended_files_of_each_role_are_read_from_the_fields_of_the_preset_mode_children_included():
    assert companions.recommended_files(SHIPPED, MODE, FIELDS) == {
        "text_encoder": [{"name": "encoder.safetensors", "sha256": TE_SHA.lower()}],
        "vae": [{"name": "ae.safetensors", "sha256": VAE_SHA}],
    }


def test_a_missing_preset_a_missing_mode_or_fields_without_recommendations_give_empty_lists():
    empty = {"text_encoder": [], "vae": []}

    assert companions.recommended_files(None, MODE, FIELDS) == empty
    assert companions.recommended_files(SHIPPED, "img2img", FIELDS) == empty
    assert companions.recommended_files(template(field("text_encoder"), field("vae", [])), MODE, FIELDS) == empty


def test_a_file_named_twice_in_the_preset_is_listed_once():
    twice = template(
        field("text_encoder", [{"name": "encoder.safetensors", "sha256": TE_SHA}]),
        field("text_encoder", [{"name": "encoder.safetensors", "sha256": TE_SHA}]),
    )

    assert companions.recommended_files(twice, MODE, FIELDS)["text_encoder"] == [{"name": "encoder.safetensors", "sha256": TE_SHA.lower()}]


@pytest.fixture
def adapter(monkeypatch):
    from src.plugin_api import presets

    asked = []

    def shipped(preset_id):
        asked.append(preset_id)
        return SHIPPED

    monkeypatch.setattr(presets, "preset_template", shipped)
    return SimpleNamespace(preset_fields=FIELDS, companion_sha256={}, load_test=SimpleNamespace(preset_id="preset-1", mode=MODE), asked=asked)


def test_the_asked_models_whose_file_is_a_recommended_one_are_named_for_their_role(catalogue, adapter):
    catalogue.add("te-good", "text_encoder", TE_SHA.lower(), visible_to=(OWNER,))
    catalogue.add("te-other", "text_encoder", OTHER_SHA, visible_to=(OWNER,))
    catalogue.add("ae-good", "vae", VAE_SHA, visible_to=(OWNER,))
    catalogue.add("ae-as-encoder", "vae", TE_SHA.lower(), visible_to=(OWNER,))

    fit = companions.fit(make_user(OWNER), adapter, {"text_encoder": ["te-other", "te-good", "ae-as-encoder"], "vae": ["ae-good"]})

    assert adapter.asked == ["preset-1"]
    assert fit == {
        "text_encoder": {"files": ["encoder.safetensors"], "recommended_ids": ["te-good"]},
        "vae": {"files": ["ae.safetensors"], "recommended_ids": ["ae-good"]},
    }


def test_a_model_the_user_may_not_use_a_missing_file_or_a_hash_not_yet_known_is_not_recommended(catalogue, adapter):
    catalogue.add("hidden", "text_encoder", TE_SHA.lower())
    catalogue.add("gone", "text_encoder", TE_SHA.lower(), present=False, visible_to=(OWNER,))
    catalogue.add("pending", "text_encoder", "", visible_to=(OWNER,))

    fit = companions.fit(make_user(OWNER), adapter, {"text_encoder": ["hidden", "gone", "pending", "unknown"], "vae": []})

    assert fit["text_encoder"]["recommended_ids"] == []


def test_an_administrator_gets_every_model_of_the_server_checked(catalogue, adapter):
    catalogue.add("te-good", "text_encoder", TE_SHA.lower())

    fit = companions.fit(make_user(ADMIN, admin=True), adapter, {"text_encoder": ["te-good"], "vae": []})

    assert fit["text_encoder"]["recommended_ids"] == ["te-good"]





def test_a_family_that_takes_one_of_the_listed_files_leaves_the_others_out(catalogue, adapter, monkeypatch):
    from src.plugin_api import presets

    both = template(
        field("text_encoder", [{"name": "larger.safetensors", "sha256": OTHER_SHA}, {"name": "encoder.safetensors", "sha256": TE_SHA}]),
        field("vae", [{"name": "ae.safetensors", "sha256": VAE_SHA}]),
    )
    monkeypatch.setattr(presets, "preset_template", lambda preset_id: both)
    adapter.companion_sha256 = {"text_encoder": (TE_SHA.lower(),)}
    catalogue.add("te-larger", "text_encoder", OTHER_SHA, visible_to=(OWNER,))
    catalogue.add("te-good", "text_encoder", TE_SHA.lower(), visible_to=(OWNER,))

    fit = companions.fit(make_user(OWNER), adapter, {"text_encoder": ["te-larger", "te-good"], "vae": []})

    assert fit["text_encoder"] == {"files": ["encoder.safetensors"], "recommended_ids": ["te-good"]}
    assert fit["vae"]["files"] == ["ae.safetensors"]
