import dataclasses
from functools import partial

import pytest
import torch
from torch import nn

from engine import ENGINE_VERSION
from engine.config import BF16, INT8_CONVROT, load_config
from engine.errors import EngineError
from engine.export import read_lora, save_lora
from engine import families
from engine.families import FamilyAdapter, Footprint, Layout, LoadTestRecipe, adapter_for, get, register, running_device, sample_settings
from engine.families.moss_image import MossImageAdapter
from engine.noise import sample_sigmas

from .test_disk import ShapedDenoiser
from .test_engine_config import EXAMPLE, SHA, load_edited, write
from .weight_support import (
    DEPTH, DIM, FFN, PUBLISHED, SIGNATURE, anima_file, ideogram_file, int8_file, klein_file, krea2_file, moss_entries, moss_file,
    qwen_image21_file, sdxl_file, write_header_file, z_image_file,
)

METHODS = {
    "accepts": 1, "load_text_encoder": 1, "encode_captions": 2, "load_vae": 1, "encode_images": 2, "decode": 2,
    "load_denoiser": 1, "check_contract": 1, "blocks": 1, "lora_targets": 1, "sample_sigmas": 3, "noisy_input": 3,
    "target": 2, "forward": 4, "sample": 8, "export_metadata": 1, "move": 2, "widen": 1, "latent_shape": 4, "layout": 1,
}


def leave_nothing(*args):
    return None


ATTRIBUTES = {
    "family": "test_family", "label": "Test family", "adapter_version": "1", "validated_core_versions": ("0.4.0",),
    "footprint": Footprint(1, 1, 1, 1, 1, 1), "noise": {}, "sample_profiles": {"only": {"steps": 4, "cfg": 1.0, "shift": 1.0}}, "bucket_step": 64, "resolutions": (512,),
    "precision": "bf16", "formats": ("bf16",), "memory_presets": (), "load_test": LoadTestRecipe("preset", "Preset", "txt2img", leave_nothing),
    "caption_style": "prose",
}


def adapter_class_without(member):
    namespace = {name: leave_nothing for name in METHODS}
    namespace.update(ATTRIBUTES)
    del namespace[member]
    return type("PartialAdapter", (FamilyAdapter,), namespace)


@pytest.mark.parametrize("method", METHODS)
def test_every_method_of_the_base_adapter_raises_not_implemented(method):
    with pytest.raises(NotImplementedError):
        getattr(FamilyAdapter(), method)(*[None] * METHODS[method])


@pytest.mark.parametrize("member", [*METHODS, *ATTRIBUTES])
def test_register_refuses_an_adapter_class_that_leaves_a_member_undefined_and_names_it(member):
    with pytest.raises(TypeError, match=member):
        register(adapter_class_without(member))


def test_register_refuses_an_adapter_class_without_any_sample_profile_and_names_the_attribute():
    namespace = {**{name: leave_nothing for name in METHODS}, **ATTRIBUTES, "sample_profiles": {}}

    with pytest.raises(TypeError, match="sample_profiles"):
        register(type("ProfilelessAdapter", (FamilyAdapter,), namespace))


def test_register_refuses_an_adapter_class_with_an_unknown_caption_style():
    namespace = {**{name: leave_nothing for name in METHODS}, **ATTRIBUTES, "caption_style": "haiku"}

    with pytest.raises(TypeError, match="haiku"):
        register(type("PoetAdapter", (FamilyAdapter,), namespace))


MEASURE = {"seconds_per_image": 163.0, "date": "2026-12-20", "card_gb": 12, "side": 1024}
TURBO = "915f15f9720849ec8bc63f314eec9cc822dd6009db7d67d1fe8abb91fac51a59"
SFT_TURBO = "632ff58fba4b09893ba591c043f447240768cf9ac989e12bffa25f5d684b6616"
SPEED = {"file": "turbo.safetensors", "sha256": TURBO, "strength": 1.0}


@pytest.mark.parametrize("profile", [
    pytest.param({"cfg": 1.0, "shift": 1.0}, id="no_steps"),
    pytest.param({"steps": 4, "shift": 1.0}, id="no_cfg"),
    pytest.param({"steps": 4, "cfg": 1.0}, id="no_shift"),
    pytest.param({"steps": 0, "cfg": 1.0, "shift": 1.0}, id="zero_steps"),
    pytest.param({"steps": True, "cfg": 1.0, "shift": 1.0}, id="bool_steps"),
    pytest.param({"steps": 4.0, "cfg": 1.0, "shift": 1.0}, id="real_steps"),
    pytest.param({"steps": 4, "cfg": 0.5, "shift": 1.0}, id="cfg_under_one"),
    pytest.param({"steps": 4, "cfg": 1.0, "shift": 0}, id="zero_shift"),
    pytest.param({"steps": 4, "cfg": "3", "shift": 1.0}, id="text_cfg"),
    pytest.param({"steps": 4, "cfg": 1.0, "shift": 1.0, "sampler": "dpmpp_2m"}, id="unknown_key"),
    pytest.param({"steps": 4, "cfg": 1.0, "shift": 1.0, "measured": {**MEASURE, "seconds_per_image": 0}}, id="zero_seconds"),
    pytest.param({"steps": 4, "cfg": 1.0, "shift": 1.0, "measured": {"seconds_per_image": 3.0}}, id="measure_without_its_context"),
    pytest.param({"steps": 4, "cfg": 1.0, "shift": 1.0, "measured": {**MEASURE, "gpu": "x"}}, id="measure_with_unknown_key"),
    pytest.param("fast", id="not_a_mapping"),
    pytest.param({"steps": 8, "cfg": 1.0, "shift": 5.0, "speed_lora": {**SPEED, "sha256": "abc"}}, id="short_speed_sha"),
    pytest.param({"steps": 8, "cfg": 1.0, "shift": 5.0, "speed_lora": {**SPEED, "strength": 0}}, id="zero_speed_strength"),
    pytest.param({"steps": 8, "cfg": 1.0, "shift": 5.0, "speed_lora": {**SPEED, "file": ""}}, id="no_speed_file"),
    pytest.param({"steps": 8, "cfg": 1.0, "shift": 5.0, "speed_lora": {"sha256": TURBO, "strength": 1.0}}, id="speed_without_file"),
])
def test_register_refuses_a_malformed_sample_profile_and_names_it(profile):
    namespace = {**{name: leave_nothing for name in METHODS}, **ATTRIBUTES, "sample_profiles": {"broken": profile}}

    with pytest.raises(TypeError, match="sample profile broken"):
        register(type("MalformedAdapter", (FamilyAdapter,), namespace))


def test_register_accepts_a_sample_profile_with_a_dated_measure(monkeypatch):
    monkeypatch.setattr(families, "_ADAPTERS", dict(families._ADAPTERS))
    profile = {"steps": 4, "cfg": 1, "shift": 1.0, "measured": MEASURE}
    namespace = {**{name: leave_nothing for name in METHODS}, **ATTRIBUTES, "family": "measured_family", "sample_profiles": {"m": profile}}

    assert register(type("MeasuredAdapter", (FamilyAdapter,), namespace)).sample_profiles == {"m": profile}


def test_an_unknown_family_is_a_config_error_that_names_it_and_lists_the_known_ones():
    with pytest.raises(EngineError) as caught:
        get("unheard_of")
    assert caught.value.error_class == "config"
    assert "unheard_of" in caught.value.message
    assert "moss_image" in caught.value.message


def test_get_returns_the_registered_moss_image_adapter_and_the_same_instance_each_time():
    adapter = get("moss_image")
    assert isinstance(adapter, MossImageAdapter)
    assert adapter.family == "moss_image"
    assert get("moss_image") is adapter
    assert register(MossImageAdapter) is MossImageAdapter


def test_noisy_input_mixes_latents_and_noise_by_the_sigma_of_each_sample():
    latents = torch.full((2, 3, 2, 2), 2.0)
    noise = torch.full((2, 3, 2, 2), 10.0)
    mixed = get("moss_image").noisy_input(latents, noise, torch.tensor([0.0, 0.25]))
    assert torch.equal(mixed[0], latents[0])
    assert torch.equal(mixed[1], torch.full((3, 2, 2), 4.0))


def test_the_target_is_the_velocity_from_the_latents_to_the_noise():
    latents = torch.tensor([[[[1.0, -2.0]]]])
    noise = torch.tensor([[[[0.5, 3.0]]]])
    assert torch.equal(get("moss_image").target(latents, noise), torch.tensor([[[[-0.5, 5.0]]]]))


def test_sample_sigmas_draws_the_training_noise_levels_with_the_noise_settings_of_the_config(tmp_path):
    noise = load_config(write(tmp_path, EXAMPLE)).noise
    drawn = get("moss_image").sample_sigmas(64, torch.Generator().manual_seed(7), noise)
    expected = sample_sigmas(64, torch.Generator().manual_seed(7), -1.09, 0.95, 0.95, 0.01, 1000)
    assert torch.equal(drawn, expected)


def test_export_metadata_names_the_architecture_and_the_run_settings_and_passes_save_lora(tmp_path):
    metadata = get("moss_image").export_metadata(load_config(write(tmp_path, EXAMPLE)))
    assert metadata == {
        "modelspec.architecture": "moss-image-base",
        "modelspec.trigger_phrase": "zxq",
        "lora.rank": "16",
        "lora.alpha": "1.0",
        "noise.sampler": "truncated_logit_normal",
        "noise.logit_mean": "-1.09",
        "noise.logit_std": "0.95",
        "noise.cutoff": "0.95",
        "noise.uniform_ratio": "0.01",
        "noise.grid_steps": "1000",
        "dataset.trigger": "zxq",
        "base_model.id": "m1",
        "base_model.sha256": SHA,
        "engine.version": ENGINE_VERSION,
    }
    path = tmp_path / "lora.safetensors"
    save_lora(path, {"w": torch.zeros(2)}, metadata)
    assert read_lora(path)[1] == metadata


def without_parent(targets):
    return [dataclasses.replace(target, parent=None) for target in targets]


def refusal(call, path):
    with pytest.raises(EngineError) as caught:
        call(path)
    assert caught.value.error_class == "weights"
    return caught.value


@pytest.mark.parametrize("build, expected", [
    (moss_file, BF16),
    (int8_file, INT8_CONVROT),
    (partial(moss_file, split=True), BF16),
])
def test_layout_reads_the_format_and_the_lora_targets_of_the_loaded_model_from_the_header(tmp_path, build, expected):
    adapter = get("moss_image")

    layout = adapter.layout(build(tmp_path / "dit.safetensors"))

    assert isinstance(layout, Layout)
    assert layout.format == expected
    assert list(layout.targets) == without_parent(adapter.lora_targets(ShapedDenoiser(DIM, FFN, DEPTH)))
    assert all(target.parent is None for target in layout.targets)


def test_layout_of_a_file_of_the_published_size_needs_only_its_header(tmp_path):
    adapter = get("moss_image")
    path = int8_file(tmp_path / "dit.safetensors", dim=PUBLISHED["dim"], ffn_dim=PUBLISHED["ffn_dim"], depth=PUBLISHED["depth"])

    layout = adapter.layout(path)

    assert layout.format == INT8_CONVROT
    assert list(layout.targets) == without_parent(adapter.lora_targets(ShapedDenoiser(**PUBLISHED)))


def test_layout_refuses_a_file_that_mixes_int8_and_bf16_projections_across_blocks(tmp_path):
    path = moss_file(tmp_path / "dit.safetensors", int8_blocks=(1,))

    error = refusal(get("moss_image").layout, path)

    assert "dit.safetensors" in error.message
    assert "MOSS-Image" in error.message
    assert "bf16" in error.message and "int8" in error.message


def no_signature():
    return {key: entry for key, entry in moss_entries().items() if key != SIGNATURE}


def missing_first_block():
    return {key: entry for key, entry in moss_entries().items() if not key.startswith("layers.0.")}


def no_descriptor():
    entries = moss_entries(int8_blocks=range(DEPTH))
    del entries["layers.0.proj.o.comfy_quant"]
    return entries


def float32_projection():
    entries = moss_entries()
    entries["layers.1.proj.ffn_down.weight"] = ("F32", entries["layers.1.proj.ffn_down.weight"][1])
    return entries


@pytest.mark.parametrize("broken", [no_signature, missing_first_block, no_descriptor, float32_projection])
def test_layout_refuses_what_accepts_refuses_with_the_same_message(tmp_path, broken):
    adapter = get("moss_image")
    path = write_header_file(tmp_path / "dit.safetensors", broken())

    assert refusal(adapter.layout, path).message == refusal(adapter.accepts, path).message


@pytest.mark.parametrize("shape", [[DIM * DIM], [0, DIM], [DIM, 0], [DIM, DIM, 1]])
def test_layout_refuses_a_projection_whose_weight_is_not_a_matrix(tmp_path, shape):
    entries = moss_entries()
    entries["layers.1.proj.o.weight"] = ("BF16", shape)
    path = write_header_file(tmp_path / "dit.safetensors", entries)

    assert "layers.1.proj.o" in refusal(get("moss_image").layout, path).message


def test_the_sample_profiles_of_moss_image_are_faithful_first_then_fast_then_the_two_speed_loras():
    profiles = get("moss_image").sample_profiles

    assert profiles == {
        "faithful": {"steps": 50, "cfg": 3.0, "shift": 5.0, "measured": MEASURE},
        "fast": {"steps": 25, "cfg": 3.0, "shift": 5.0},
        "turbo": {
            "steps": 8, "cfg": 1.0, "shift": 5.0, "measured": {**MEASURE, "seconds_per_image": 31.0},
            "speed_lora": {"file": "HaDeS-MOSS-Turbo-8steps-v2.0.safetensors", "sha256": TURBO, "strength": 1.0},
        },
        "turbo_sft": {
            "steps": 4, "cfg": 1.0, "shift": 5.0,
            "speed_lora": {"file": "moss_image_sft_4_steps_lora_v2_600_avg_rank_72_bf16.safetensors", "sha256": SFT_TURBO, "strength": 1.0},
        },
    }
    assert list(profiles) == ["faithful", "fast", "turbo", "turbo_sft"]


def test_register_accepts_a_sample_profile_drawn_with_a_speed_lora(monkeypatch):
    monkeypatch.setattr(families, "_ADAPTERS", dict(families._ADAPTERS))
    profile = {"steps": 8, "cfg": 1.0, "shift": 5.0, "speed_lora": SPEED}
    namespace = {**{name: leave_nothing for name in METHODS}, **ATTRIBUTES, "family": "speed_family", "sample_profiles": {"t": profile}}

    assert register(type("SpeedAdapter", (FamilyAdapter,), namespace)).sample_profiles == {"t": profile}


def test_the_sample_settings_of_a_profile_are_its_steps_cfg_and_shift_only():
    assert sample_settings({"steps": 4, "cfg": 2.0, "shift": 3.0, "measured": MEASURE}) == {"steps": 4, "cfg": 2.0, "shift": 3.0}


@pytest.mark.parametrize("profile", ["faithful", "fast", "turbo", "turbo_sft"])
def test_the_training_settings_of_the_moss_adapter_make_a_config_the_engine_accepts(tmp_path, profile):
    adapter = get("moss_image")
    sampling = adapter.sample_profiles[profile]
    preset = next(entry for entry in adapter.memory_presets if entry["format"] == INT8_CONVROT)
    document = {
        **EXAMPLE,
        "noise": dict(adapter.noise),
        "buckets": {"area": max(adapter.resolutions) ** 2, "step": adapter.bucket_step, "upscale": False},
        "training": {**EXAMPLE["training"], "precision": adapter.precision},
        "memory_preset": {key: value for key, value in preset.items() if key not in ("format", "lora_compute")},
        "lora": {**EXAMPLE["lora"], "compute": preset["lora_compute"]},
        "samples": {**EXAMPLE["samples"], **sample_settings(sampling)},
    }

    config = load_config(write(tmp_path, document))

    assert isinstance(adapter.footprint, Footprint)
    assert config.memory_preset.id == preset["id"]
    assert config.memory_preset.measured == preset["measured"]
    assert config.memory_preset.text_encoder_on_cpu is True
    assert config.memory_preset.decode_on_cpu is True
    assert config.memory_preset.text_encoder_gpu_min_free_mib == 9200
    assert (config.memory_preset.compile, config.lora.compute) == ("blocks", "model")
    assert {"steps": config.samples.steps, "cfg": config.samples.cfg, "shift": config.samples.shift} == sample_settings(sampling)
    assert all(resolution % adapter.bucket_step == 0 for resolution in adapter.resolutions)


def test_the_load_test_of_moss_image_runs_the_text_to_image_mode_of_the_moss_image_preset():
    recipe = get("moss_image").load_test

    assert (recipe.preset_id, recipe.preset_name, recipe.mode) == ("01M52YQH5XRAH60J82RY5NTM2V", "MOSS-Image", "txt2img")


def test_the_load_test_form_asks_for_a_few_custom_steps_at_512_pixels_with_the_three_models_and_the_lora_at_full_strength():
    form = get("moss_image").load_test.form_data(denoiser="dit", text_encoder="te", vae="ae", lora="lora-1")

    assert form == {
        "speed_profile": "custom",
        "steps": 8,
        "resolution": "512x512",
        "diffusion_model": "model:dit",
        "text_encoder": "model:te",
        "vae": "model:ae",
        "loras": [{"model": "model:lora-1", "strength": 1.0}],
    }


@pytest.mark.parametrize("found", [INT8_CONVROT, BF16])
def test_a_run_file_gets_the_adapter_of_its_family_when_the_family_reads_the_format_of_its_base_model(tmp_path, found):
    assert adapter_for(load_edited(tmp_path, ("weights.denoiser.format", found))) is get("moss_image")


def test_a_run_file_whose_base_model_format_its_family_does_not_read_is_refused_with_the_dotted_key(tmp_path):
    with pytest.raises(EngineError) as caught:
        adapter_for(load_edited(tmp_path, ("weights.denoiser.format", "fp8")))

    assert caught.value.error_class == "config"
    assert caught.value.detail == {"key": "weights.denoiser.format"}
    assert "fp8" in caught.value.message and "int8_convrot, bf16" in caught.value.message


@pytest.mark.parametrize("family, build, count", [
    ("moss_image", moss_file, 2), ("flux2_klein", klein_file, 5), ("z_image", z_image_file, 7), ("anima", anima_file, 3),
    ("krea2", krea2_file, 3), ("qwen_image21", qwen_image21_file, 3), ("ideogram4", ideogram_file, 3), ("sdxl", sdxl_file, 70),
])
def test_the_blocks_of_a_file_are_weighed_one_by_one_and_nothing_else_of_it_is(tmp_path, family, build, count):
    path = tmp_path / "weights.safetensors"
    build(path)

    sizes = get(family).block_bytes(path)

    assert len(sizes) == count and min(sizes) > 0
    assert sum(sizes) < path.stat().st_size


def test_a_model_partly_kept_on_the_processor_runs_on_the_other_device():
    model = nn.Sequential(nn.Linear(2, 2), nn.Linear(2, 2, device="meta"))

    assert running_device(model).type == "meta"
    assert running_device(model[0]).type == "cpu"
