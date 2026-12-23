import pytest

from engine.config import BF16, INT8_CONVROT
from engine.errors import EngineError
from engine.families import FAMILIES, adapter_for, get
from engine.lora import KIND_FUSED_QKV, KIND_LINEAR

from .test_engine_config import load_edited
from .weight_support import FLUX3_DEPTH, FLUX3_HIDDEN, FLUX3_MLP, FLUX3_SINGLES, flux3_entries, flux3_file, klein_file, write_header_file

BLOCKS = 2 * FLUX3_DEPTH + FLUX3_SINGLES


@pytest.fixture
def adapter():
    return get("flux3_klein")


def refusal(adapter, path):
    with pytest.raises(EngineError) as caught:
        adapter.layout(path)
    assert caught.value.error_class == "weights"
    assert caught.value.detail == {"file": path.name}
    return caught.value.message


@pytest.mark.parametrize("prefix", ["", "diffusion_model.", "model.diffusion_model."])
def test_a_file_has_the_targets_of_the_image_text_and_joint_blocks_and_none_of_the_reference_blocks(adapter, tmp_path, prefix):
    path = flux3_file(tmp_path / "flux3.safetensors", prefix=prefix)

    layout = adapter.layout(path)

    hidden, mlp = FLUX3_HIDDEN, FLUX3_MLP
    assert layout.format == BF16 and len(layout.targets) == 4 * BLOCKS
    assert not any("image_cond" in stem for target in layout.targets for stem in target.stems)
    found = {target.stems[0]: (target.kind, target.in_features, target.out_features) for target in layout.targets}
    assert found["lora_unet_content_mode_blocks_image_1_q_proj"] == (KIND_FUSED_QKV, hidden, 3 * hidden)
    assert found["lora_unet_txt_mode_blocks_0_mlp_in"] == (KIND_LINEAR, hidden, 2 * mlp)
    assert found["lora_unet_single_blocks_2_mlp_out"] == (KIND_LINEAR, mlp, hidden)
    assert adapter.accepts(path) is None


def test_files_with_fused_and_separate_attention_give_loras_with_the_same_names(adapter, tmp_path):
    fused, split = (adapter.layout(flux3_file(tmp_path / f"{split}.safetensors", split=split)) for split in (False, True))

    names = [{stem for target in layout.targets for stem in target.stems} for layout in (fused, split)]
    assert names[0] == names[1] and len(names[0]) == 6 * BLOCKS
    assert {target.kind for target in split.targets} == {KIND_LINEAR}


@pytest.mark.parametrize("options, words", [
    ({"distilled": True}, "is the distilled model"),
    ({"dtype": "F32"}, "as F32"),
    ({"dtype": "I8", "descriptor": False}, "without its quantisation descriptor"),
])
def test_the_distilled_model_and_other_number_types_are_refused_with_the_reason(adapter, tmp_path, options, words):
    assert words in refusal(adapter, flux3_file(tmp_path / "flux3.safetensors", **options))


def test_a_file_of_the_previous_generation_is_refused(adapter, tmp_path):
    assert "is not a FLUX 3 Image Klein diffusion model" in refusal(adapter, klein_file(tmp_path / "klein.safetensors"))


def test_a_file_missing_a_text_block_is_refused_naming_it(adapter, tmp_path):
    entries = {key: value for key, value in flux3_entries().items() if not key.startswith("txt_mode_blocks.0.")}

    assert "misses text block 0 of its 2" in refusal(adapter, write_header_file(tmp_path / "gap.safetensors", entries))


def test_a_text_encoder_file_without_its_vision_part_is_refused_before_it_is_loaded(adapter, tmp_path):
    path = write_header_file(tmp_path / "qwen3.safetensors", {"model.embed_tokens.weight": ("BF16", [4, 2560])})

    with pytest.raises(EngineError) as caught:
        adapter.load_text_encoder(path)
    assert "needs the Qwen3-VL-4B text encoder file" in caught.value.message


def test_the_family_is_offered_without_a_measured_memory_preset_and_reads_int8_and_bf16(adapter, tmp_path):
    assert "flux3_klein" in FAMILIES and adapter.memory_presets == ()
    assert adapter.layout(flux3_file(tmp_path / "int8.safetensors", dtype="I8")).format == INT8_CONVROT
    for stored in (BF16, INT8_CONVROT):
        assert adapter_for(load_edited(tmp_path, ("family", "flux3_klein"), ("weights.denoiser.format", stored))) is adapter
