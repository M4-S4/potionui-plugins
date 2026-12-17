import importlib
import sys
from types import SimpleNamespace

import pytest

from scripts.preset_render import load_all_presets
from src.features.forms.binding import bind_form
from src.features.generation.dto import GenerationRequest
from src.features.models.form_refs import make_model_ref
from test_lora_trainer_support import PLUGIN_ROOT, forget_plugin_modules

FAMILY = "moss_image"
MODELS = {"denoiser": "denoiser-id", "text_encoder": "encoder-id", "vae": "vae-id"}
FIELDS = {"denoiser": "diffusion_model", "text_encoder": "text_encoder", "vae": "vae"}
LORA = "lora-id"
RUN = {
    "id": "01M52YQH5XRAH60J82RY5NTM2W",
    "output_model_id": LORA,
    "config": {
        "family": FAMILY,
        "dataset": {"trigger": "zxq", "class_word": "woman"},
        "weights": {role: {"model_id": model_id} for role, model_id in MODELS.items()},
    },
}


@pytest.fixture
def plugin():
    path = list(sys.path)
    forget_plugin_modules()
    sys.path.insert(0, str(PLUGIN_ROOT))
    importlib.invalidate_caches()
    try:
        yield SimpleNamespace(
            recipe=importlib.import_module("engine.families").get(FAMILY).load_test,
            load_test=importlib.import_module("backend.load_test"),
        )
    finally:
        forget_plugin_modules()
        sys.path[:] = path


@pytest.fixture(scope="module")
def presets():
    loaded, _ = load_all_presets(include_plugins=False)
    return {preset.id: preset for preset in loaded}


def test_the_load_test_runs_a_mode_of_the_moss_image_preset_the_core_ships(plugin, presets):
    preset = presets[plugin.recipe.preset_id]

    assert preset.name == plugin.recipe.preset_name
    assert plugin.recipe.mode in preset.modes


def test_the_load_test_form_binds_against_the_shipped_preset_and_keeps_its_steps_size_models_and_lora(plugin, presets, tmp_path):
    form = plugin.recipe.form_data(**MODELS, lora=LORA)

    bound = bind_form(
        presets[plugin.recipe.preset_id], plugin.recipe.mode, form_name=None, raw_form_data=form,
        user_id=None, storage_dir=str(tmp_path),
    )

    values = bound.values
    assert (values["speed_profile"], values["steps"], values["resolution"]) == (
        form["speed_profile"], form["steps"], form["resolution"],
    )
    assert {role: values[field] for role, field in FIELDS.items()} == {
        role: make_model_ref(model_id) for role, model_id in MODELS.items()
    }
    assert values["loras"] == [{"model": make_model_ref(LORA), "strength": 1.0}]
    assert not [name for name in form if name in bound.stripped or name in bound.admin_pinned]


def test_the_load_test_request_of_an_exported_run_is_a_generation_request_the_core_accepts(plugin):
    _, request = plugin.load_test.request_for(RUN)

    validated = GenerationRequest.model_validate(request)

    assert (validated.preset_id, validated.mode, validated.prompt) == (
        plugin.recipe.preset_id, plugin.recipe.mode, request["prompt"],
    )
    assert validated.form_data == plugin.recipe.form_data(**MODELS, lora=LORA)
    assert validated.idempotency_key == request["idempotency_key"]
    assert RUN["id"] in validated.idempotency_key
