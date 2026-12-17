import pytest
import torch

from engine import ENGINE_VERSION
from engine.config import load_config
from engine.errors import EngineError
from engine.export import read_lora, save_lora
from engine.families import FamilyAdapter, get, register
from engine.families.moss_image import MossImageAdapter
from engine.noise import sample_sigmas

from .test_engine_config import EXAMPLE, SHA, write

METHODS = {
    "accepts": 1, "load_text_encoder": 1, "encode_captions": 2, "load_vae": 1, "encode_images": 2, "decode": 2,
    "load_denoiser": 1, "check_contract": 1, "blocks": 1, "lora_targets": 1, "sample_sigmas": 3, "noisy_input": 3,
    "target": 2, "forward": 4, "sample": 8, "export_metadata": 1, "move": 2, "latent_shape": 4,
}
ATTRIBUTES = {"family": "test_family", "adapter_version": "1", "validated_core_versions": ("0.4.0",)}


def leave_nothing(*args):
    return None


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


def test_an_unknown_family_is_a_config_error_that_names_it_and_lists_the_known_ones():
    with pytest.raises(EngineError) as caught:
        get("sdxl")
    assert caught.value.error_class == "config"
    assert "sdxl" in caught.value.message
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
