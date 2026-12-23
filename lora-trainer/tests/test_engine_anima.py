from types import SimpleNamespace

import pytest
import torch

from engine.config import BF16, INT8_CONVROT
from engine.errors import EngineError
from engine.families import FAMILIES, Conditioning, adapter_for, get, pack

from .test_engine_config import load_edited
from .weight_support import ANIMA_DEPTH, ANIMA_DIM, ANIMA_FFN, ANIMA_TEXT, anima_entries, anima_file, write_header_file, z_image_file


@pytest.fixture
def adapter():
    return get("anima")


def refusal(adapter, path):
    with pytest.raises(EngineError) as caught:
        adapter.layout(path)
    assert caught.value.error_class == "weights"
    assert caught.value.detail == {"file": path.name}
    return caught.value.message


@pytest.mark.parametrize("prefix", ["", "net.", "diffusion_model.", "model.diffusion_model."])
def test_a_bf16_file_has_ten_targets_for_each_main_block_and_none_in_the_language_adapter(adapter, tmp_path, prefix):
    path = anima_file(tmp_path / "anima.safetensors", prefix=prefix)

    layout = adapter.layout(path)

    assert layout.format == BF16
    assert len(layout.targets) == 10 * ANIMA_DEPTH
    found = {target.stems: (target.in_features, target.out_features) for target in layout.targets}
    assert found[("lora_unet_blocks_2_self_attn_output_proj",)] == (ANIMA_DIM, ANIMA_DIM)
    assert found[("lora_unet_blocks_0_cross_attn_k_proj",)] == (ANIMA_TEXT, ANIMA_DIM)
    assert found[("lora_unet_blocks_1_mlp_layer1",)] == (ANIMA_DIM, ANIMA_FFN)
    assert not [stems for stems in found if "llm_adapter" in stems[0]]
    assert adapter.accepts(path) is None


def test_an_int8_file_is_read_as_int8_and_refused_without_its_descriptor(adapter, tmp_path):
    assert adapter.layout(anima_file(tmp_path / "a.safetensors", dtype="I8")).format == INT8_CONVROT
    assert "without its quantisation descriptor" in refusal(adapter, anima_file(tmp_path / "b.safetensors", dtype="I8", descriptor=False))


def test_a_z_image_file_is_refused_as_not_an_anima_model(adapter, tmp_path):
    assert "is not an Anima diffusion model" in refusal(adapter, z_image_file(tmp_path / "z.safetensors"))


@pytest.mark.parametrize("gone, words", [
    ("blocks.1.", "misses main block 1 of its 3"),
    ("blocks.", "has no main block"),
    ("blocks.0.cross_attn.v_proj", "misses the weight of blocks.0.cross_attn.v_proj"),
])
def test_a_file_missing_a_block_or_a_projection_is_refused_naming_it(adapter, tmp_path, gone, words):
    entries = {key: value for key, value in anima_entries().items() if not key.startswith(gone)}

    assert words in refusal(adapter, write_header_file(tmp_path / "gap.safetensors", entries))


def test_anima_is_offered_without_a_measured_memory_preset_and_reads_tags(adapter, tmp_path):
    assert "anima" in FAMILIES and adapter.memory_presets == ()
    assert adapter.caption_style == "tags"
    for stored in (BF16, INT8_CONVROT):
        assert adapter_for(load_edited(tmp_path, ("family", "anima"), ("weights.denoiser.format", stored))) is adapter


def test_a_latent_has_sixteen_channels_and_an_eighth_of_each_side(adapter):
    module = SimpleNamespace(config=SimpleNamespace(in_channels=16))

    assert adapter.latent_shape(module, 2, 1024, 768) == (2, 16, 128, 96)


def test_each_caption_goes_through_the_model_alone_with_its_own_tokens_and_a_time_axis(adapter):
    seen = []

    def module(x, sigma, context, t5xxl_ids):
        seen.append((tuple(x.shape), tuple(context.shape), t5xxl_ids.tolist()))
        return x * sigma.reshape(-1, 1, 1, 1, 1)

    rows = [{"context": torch.ones(2, 4), "tokens": torch.tensor([5, 0, 1])}, {"context": torch.ones(3, 4), "tokens": torch.tensor([1])}]
    output = adapter.forward(module, torch.ones(2, 16, 8, 6), torch.tensor([1.0, 2.0]), pack(rows))

    assert seen == [((1, 16, 1, 8, 6), (1, 2, 4), [[5, 0, 1]]), ((1, 16, 1, 8, 6), (1, 3, 4), [[1]])]
    assert output.shape == (2, 16, 8, 6)
    assert output[:, 0, 0, 0].tolist() == [1.0, 2.0]


def test_packed_rows_come_back_as_they_were_and_only_the_context_changes_number_type():
    rows = [{"context": torch.randn(2, 4), "tokens": torch.tensor([32000, 1])}, {"context": torch.randn(3, 4), "tokens": torch.tensor([7, 0, 31999, 1])}]

    placed = pack(rows).to("cpu", torch.bfloat16)

    assert placed.context.dtype == torch.bfloat16
    for before, after in zip(rows, placed.rows(), strict=True):
        assert torch.equal(after["context"], before["context"].to(torch.bfloat16))
        assert torch.equal(after["tokens"], before["tokens"])


def test_a_conditioning_without_tokens_keeps_only_its_context():
    cond = Conditioning(torch.arange(12.0).reshape(2, 3, 2), torch.tensor([[True, True, False], [True, True, True]]))

    assert [sorted(row) for row in cond.rows()] == [["context"], ["context"]]
    assert pack(cond.rows()).tokens is None
    assert pack(cond.rows()).mask.tolist() == cond.mask.tolist()


class Encoder:
    def __init__(self):
        self.texts = []

    def encode(self, texts):
        self.texts += texts
        return {"context": torch.ones(1, 1, 4), "attention_mask": torch.zeros(1, 1), "t5xxl_ids": torch.tensor([[3, 1]])}


def test_the_empty_caption_keeps_the_one_position_the_model_reads_at_generation(adapter):
    cond = adapter.encode_captions(Encoder(), [""])

    assert cond.mask.tolist() == [[True]]
    assert cond.tokens.tolist() == [[3, 1]]


@pytest.mark.parametrize("written", ["saber (fate), [x]", r"saber \(fate\), \[x\]"])
def test_the_brackets_of_a_tag_are_escaped_once_so_that_they_are_no_prompt_weight(adapter, written):
    encoder = Encoder()

    adapter.encode_captions(encoder, [written])

    assert encoder.texts == [r"saber \(fate\), \[x\]"]


def test_the_export_names_the_architecture(adapter, tmp_path):
    assert adapter.export_metadata(load_edited(tmp_path, ("family", "anima")))["modelspec.architecture"] == "anima"
