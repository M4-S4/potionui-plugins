from types import SimpleNamespace

import pytest
import torch

from engine.config import BF16, INT8_CONVROT
from engine.errors import EngineError
from engine.families import FAMILIES, adapter_for, get, pack

from .test_engine_config import load_edited
from .weight_support import KREA2_DEPTH, KREA2_DIM, KREA2_FFN, KREA2_KV, krea2_entries, krea2_file, qwen_image21_file, write_header_file


@pytest.fixture
def adapter():
    return get("krea2")


def refusal(adapter, path):
    with pytest.raises(EngineError) as caught:
        adapter.layout(path)
    assert caught.value.error_class == "weights"
    assert caught.value.detail == {"file": path.name}
    return caught.value.message


@pytest.mark.parametrize("prefix", ["", "diffusion_model.", "model.diffusion_model."])
def test_a_bf16_file_has_eight_targets_for_each_main_block_and_none_in_the_text_fusion(adapter, tmp_path, prefix):
    path = krea2_file(tmp_path / "krea.safetensors", prefix=prefix)

    layout = adapter.layout(path)

    assert layout.format == BF16
    assert len(layout.targets) == 8 * KREA2_DEPTH
    found = {target.stems: (target.in_features, target.out_features) for target in layout.targets}
    assert found[("lora_unet_blocks_2_attn_wk",)] == (KREA2_DIM, KREA2_KV)
    assert found[("lora_unet_blocks_0_attn_gate",)] == (KREA2_DIM, KREA2_DIM)
    assert found[("lora_unet_blocks_1_mlp_gate",)] == (KREA2_DIM, KREA2_FFN)
    assert not [stems for stems in found if "txtfusion" in stems[0]]
    assert adapter.accepts(path) is None


def test_an_int8_file_is_read_as_int8_and_refused_without_its_descriptor(adapter, tmp_path):
    assert adapter.layout(krea2_file(tmp_path / "a.safetensors", dtype="I8")).format == INT8_CONVROT
    assert "without its quantisation descriptor" in refusal(adapter, krea2_file(tmp_path / "b.safetensors", dtype="I8", descriptor=False))


def test_an_fp8_file_and_a_file_of_another_family_are_refused(adapter, tmp_path):
    assert "as F8_E4M3" in refusal(adapter, krea2_file(tmp_path / "fp8.safetensors", dtype="F8_E4M3"))
    assert "is not a Krea 2 diffusion model" in refusal(adapter, qwen_image21_file(tmp_path / "qwen.safetensors"))


@pytest.mark.parametrize("gone, words", [
    ("blocks.1.", "misses main block 1 of its 3"),
    ("blocks.", "has no main block"),
    ("blocks.0.attn.wo", "misses the weight of blocks.0.attn.wo"),
])
def test_a_file_missing_a_block_or_a_projection_is_refused_naming_it(adapter, tmp_path, gone, words):
    entries = {key: value for key, value in krea2_entries().items() if not key.startswith(gone)}

    assert words in refusal(adapter, write_header_file(tmp_path / "gap.safetensors", entries))


def test_krea2_is_offered_without_a_measured_memory_preset_and_reads_prose(adapter, tmp_path):
    assert "krea2" in FAMILIES and adapter.memory_presets == ()
    assert adapter.caption_style == "prose"
    for stored in (BF16, INT8_CONVROT):
        assert adapter_for(load_edited(tmp_path, ("family", "krea2"), ("weights.denoiser.format", stored))) is adapter


def test_a_latent_takes_its_channels_from_the_setting_the_model_names_differently(adapter):
    module = SimpleNamespace(config=SimpleNamespace(channels=16))

    assert adapter.latent_shape(module, 2, 1024, 768) == (2, 16, 128, 96)


class Encoder:
    def encode(self, texts):
        length = len(texts[0].split()) + 1
        return {"context": torch.full((1, length, 12, 4), float(length)), "attention_mask": torch.ones(1, length)}


def test_captions_keep_the_twelve_text_layers_of_each_token_and_go_through_the_model_without_padding(adapter):
    seen = []

    def module(x, sigma, context):
        seen.append(tuple(context.shape))
        return x

    cond = adapter.encode_captions(Encoder(), ["a", "a red cat"])
    repacked = pack(cond.rows())
    adapter.forward(module, torch.ones(2, 16, 4, 4), torch.ones(2), repacked)

    assert cond.context.shape == (2, 4, 12, 4) and torch.equal(cond.context, repacked.context)
    assert seen == [(1, 2, 12, 4), (1, 4, 12, 4)]


def test_the_export_names_the_architecture(adapter, tmp_path):
    assert adapter.export_metadata(load_edited(tmp_path, ("family", "krea2")))["modelspec.architecture"] == "krea-2"
