from types import SimpleNamespace

import pytest
import torch

from engine.config import BF16, INT8_CONVROT
from engine.errors import EngineError
from engine.families import FAMILIES, Conditioning, adapter_for, get

from .test_engine_config import load_edited
from .weight_support import QWEN21_DEPTH, QWEN21_DIM, anima_file, qwen_image21_entries, qwen_image21_file, write_header_file


@pytest.fixture
def adapter():
    return get("qwen_image21")


def refusal(adapter, path):
    with pytest.raises(EngineError) as caught:
        adapter.layout(path)
    assert caught.value.error_class == "weights"
    assert caught.value.detail == {"file": path.name}
    return caught.value.message


@pytest.mark.parametrize("prefix", ["", "diffusion_model.", "model.diffusion_model."])
def test_a_bf16_file_has_six_targets_for_each_block_the_fused_gate_included(adapter, tmp_path, prefix):
    path = qwen_image21_file(tmp_path / "qwen.safetensors", prefix=prefix)

    layout = adapter.layout(path)

    assert layout.format == BF16
    assert len(layout.targets) == 6 * QWEN21_DEPTH
    found = {target.stems: (target.in_features, target.out_features) for target in layout.targets}
    assert found[("lora_unet_transformer_blocks_0_attn_to_out_0",)] == (QWEN21_DIM, QWEN21_DIM)
    assert found[("lora_unet_transformer_blocks_2_img_mlp_gate_up",)] == (QWEN21_DIM, 6 * QWEN21_DIM)
    assert found[("lora_unet_transformer_blocks_1_img_mlp_out",)] == (3 * QWEN21_DIM, QWEN21_DIM)
    assert adapter.accepts(path) is None


def test_an_int8_file_is_read_as_int8_and_refused_without_its_descriptor(adapter, tmp_path):
    assert adapter.layout(qwen_image21_file(tmp_path / "a.safetensors", dtype="I8")).format == INT8_CONVROT
    assert "without its quantisation descriptor" in refusal(adapter, qwen_image21_file(tmp_path / "b.safetensors", dtype="I8", descriptor=False))


def test_a_file_of_another_family_or_with_the_gate_in_two_parts_is_refused(adapter, tmp_path):
    assert "is not a Qwen-Image 2.1 diffusion model" in refusal(adapter, anima_file(tmp_path / "anima.safetensors"))
    assert "stores gate_up in two parts" in refusal(adapter, qwen_image21_file(tmp_path / "split.safetensors", split=True))


@pytest.mark.parametrize("gone, words", [
    ("transformer_blocks.1.", "misses main block 1 of its 3"),
    ("transformer_blocks.", "has no main block"),
    ("transformer_blocks.0.img_mlp.gate_up", "misses the weight of transformer_blocks.0.img_mlp.gate_up"),
])
def test_a_file_missing_a_block_or_a_projection_is_refused_naming_it(adapter, tmp_path, gone, words):
    entries = {key: value for key, value in qwen_image21_entries().items() if not key.startswith(gone)}

    assert words in refusal(adapter, write_header_file(tmp_path / "gap.safetensors", entries))


def test_qwen_image21_is_offered_and_reads_prose(adapter, tmp_path):
    assert "qwen_image21" in FAMILIES
    assert adapter.caption_style == "prose"
    for stored in (BF16, INT8_CONVROT):
        assert adapter_for(load_edited(tmp_path, ("family", "qwen_image21"), ("weights.denoiser.format", stored))) is adapter


def test_a_latent_has_sixty_four_channels_and_a_sixteenth_of_each_side(adapter):
    module = SimpleNamespace(config=SimpleNamespace(in_channels=64))

    assert adapter.latent_shape(module, 2, 1024, 768) == (2, 64, 64, 48)
    assert (adapter.footprint.latent_channels, adapter.footprint.latent_factor) == (64, 16)


def test_captions_of_different_lengths_go_through_the_model_without_padding(adapter):
    seen = []

    def module(x, sigma, context):
        seen.append(tuple(context.shape[:2]))
        return x

    mask = torch.tensor([[True, True, False], [True, True, True]])
    adapter.forward(module, torch.ones(2, 64, 4, 4), torch.ones(2), Conditioning(torch.ones(2, 3, 4), mask))

    assert seen == [(1, 2), (1, 3)]


def test_the_export_names_the_architecture(adapter, tmp_path):
    assert adapter.export_metadata(load_edited(tmp_path, ("family", "qwen_image21")))["modelspec.architecture"] == "qwen-image-2.1"


def test_samples_and_the_load_test_are_drawn_without_guidance(adapter):
    profiles = adapter.sample_profiles

    assert {name: (profile["steps"], profile["cfg"]) for name, profile in profiles.items()} == {"faithful": (40, 1.0), "fast": (20, 1.0)}
    assert adapter.load_test.form_data("a", "b", "c", "d")["cfg"] == 1.0
