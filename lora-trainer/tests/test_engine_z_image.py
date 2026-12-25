from types import SimpleNamespace

import pytest
import torch

from engine.config import BF16, INT8_CONVROT
from engine.errors import EngineError
from engine.families import FAMILIES, Conditioning, adapter_for, get

from .test_engine_config import load_edited
from .weight_support import Z_IMAGE_DEPTH, Z_IMAGE_DIM, Z_IMAGE_FFN, Z_IMAGE_REFINERS, klein_file, write_header_file, z_image_entries, z_image_file


@pytest.fixture
def adapter():
    return get("z_image")


def refusal(adapter, path):
    with pytest.raises(EngineError) as caught:
        adapter.layout(path)
    assert caught.value.error_class == "weights"
    assert caught.value.detail == {"file": path.name}
    return caught.value.message


@pytest.mark.parametrize("prefix", ["", "diffusion_model.", "model.diffusion_model."])
def test_a_bf16_file_has_five_targets_for_each_refiner_and_main_block_with_their_widths_and_loader_stems(adapter, tmp_path, prefix):
    path = z_image_file(tmp_path / "z.safetensors", prefix=prefix)

    layout = adapter.layout(path)

    dim, ffn = Z_IMAGE_DIM, Z_IMAGE_FFN
    assert layout.format == BF16
    assert len(layout.targets) == 5 * (2 * Z_IMAGE_REFINERS + Z_IMAGE_DEPTH)
    found = {target.stems: (target.in_features, target.out_features) for target in layout.targets}
    assert found[("lora_unet_noise_refiner_1_attention_qkv",)] == (dim, 3 * dim)
    assert found[("lora_unet_context_refiner_0_attention_out",)] == (dim, dim)
    assert found[("lora_unet_layers_2_feed_forward_w1",)] == (dim, ffn)
    assert found[("lora_unet_layers_2_feed_forward_w2",)] == (ffn, dim)
    assert adapter.accepts(path) is None


@pytest.mark.parametrize("refiner", ["BF16", "I8"])
def test_an_int8_file_is_read_as_int8_with_or_without_quantised_refiners(adapter, tmp_path, refiner):
    assert adapter.layout(z_image_file(tmp_path / "z.safetensors", dtype="I8", refiner_dtype=refiner)).format == INT8_CONVROT


def test_an_int8_projection_without_its_descriptor_is_refused(adapter, tmp_path):
    assert "without its quantisation descriptor" in refusal(adapter, z_image_file(tmp_path / "z.safetensors", dtype="I8", descriptor=False))


def test_a_file_in_another_number_type_is_refused_with_it(adapter, tmp_path):
    assert "as F32" in refusal(adapter, z_image_file(tmp_path / "z.safetensors", dtype="F32"))


def test_a_klein_file_is_refused_as_not_a_z_image_model(adapter, tmp_path):
    assert "is not a Z-Image diffusion model" in refusal(adapter, klein_file(tmp_path / "klein.safetensors"))


def test_the_narrower_model_of_the_same_architecture_is_refused_with_its_width(adapter, tmp_path):
    assert "is 2304 wide" in refusal(adapter, z_image_file(tmp_path / "older.safetensors", dim=2304))


@pytest.mark.parametrize("gone, words", [
    ("layers.1.", "misses main block 1 of its 3"),
    ("context_refiner.", "has no context refiner block"),
    ("layers.0.attention.qkv", "misses the weight of layers.0.attention.qkv"),
])
def test_a_file_missing_a_block_or_a_projection_is_refused_naming_it(adapter, tmp_path, gone, words):
    entries = {key: value for key, value in z_image_entries().items() if not key.startswith(gone)}

    assert words in refusal(adapter, write_header_file(tmp_path / "gap.safetensors", entries))


def test_z_image_is_offered_and_reads_int8_and_bf16(adapter, tmp_path):
    assert "z_image" in FAMILIES
    for stored in (BF16, INT8_CONVROT):
        assert adapter_for(load_edited(tmp_path, ("family", "z_image"), ("weights.denoiser.format", stored))) is adapter


def test_a_latent_has_sixteen_channels_and_an_eighth_of_each_side(adapter):
    module = SimpleNamespace(params=SimpleNamespace(in_channels=16))

    assert adapter.latent_shape(module, 2, 1024, 768) == (2, 16, 128, 96)
    assert (adapter.footprint.latent_channels, adapter.footprint.latent_factor) == (16, 8)


def test_captions_of_one_length_go_through_the_model_together_and_others_one_at_a_time_without_padding(adapter):
    seen = []

    def module(x, sigma, context):
        seen.append(tuple(context.shape[:2]))
        return x * sigma.reshape(-1, 1)

    x, sigma, context = torch.ones(3, 2), torch.tensor([1.0, 2.0, 3.0]), torch.zeros(3, 6, 4)
    lengths = torch.tensor([[4], [4], [4]])
    together = adapter.forward(module, x, sigma, Conditioning(context, torch.arange(6)[None] < lengths))
    lengths = torch.tensor([[4], [6], [2]])
    apart = adapter.forward(module, x, sigma, Conditioning(context, torch.arange(6)[None] < lengths))

    assert seen == [(3, 4), (1, 4), (1, 6), (1, 2)]
    assert together.tolist() == apart.tolist() == [[1.0, 1.0], [2.0, 2.0], [3.0, 3.0]]


def test_the_export_names_the_architecture_and_the_noise_settings(adapter, tmp_path):
    metadata = adapter.export_metadata(load_edited(tmp_path, ("family", "z_image")))

    assert metadata["modelspec.architecture"] == "z-image"
    assert metadata["modelspec.trigger_phrase"] == metadata["dataset.trigger"]


def test_the_samples_are_never_drawn_with_the_few_steps_that_leave_them_blurred(adapter):
    assert min(profile["steps"] for profile in adapter.sample_profiles.values()) >= 30
