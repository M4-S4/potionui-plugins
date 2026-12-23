from types import SimpleNamespace

import pytest
import torch

from engine.config import BF16, INT8_CONVROT
from engine.errors import EngineError
from engine.families import FAMILIES, adapter_for, get
from engine.families.minimax_h3_image import LEVELS

from .test_engine_config import load_edited
from .weight_support import (
    H3_DEPTH, H3_DIM, H3_FFN, H3_INNER, krea2_file, minimax_h3_image_entries, minimax_h3_image_file, write_header_file,
)

TRAINING_LORA = {"model_id": "m9", "sha256": "a" * 64, "strength": 1.0, "path": "/models/adapter.safetensors"}


@pytest.fixture
def adapter():
    return get("minimax_h3_image")


def refusal(adapter, path):
    with pytest.raises(EngineError) as caught:
        adapter.layout(path)
    assert caught.value.error_class == "weights"
    assert caught.value.detail == {"file": path.name}
    return caught.value.message


@pytest.mark.parametrize("prefix", ["", "diffusion_model.", "model.diffusion_model."])
@pytest.mark.parametrize("dtype, stored", [("I8", INT8_CONVROT), ("BF16", BF16)])
def test_a_file_has_four_targets_for_each_main_block_and_none_in_the_text_refiner(adapter, tmp_path, prefix, dtype, stored):
    layout = adapter.layout(minimax_h3_image_file(tmp_path / "h3.safetensors", prefix=prefix, dtype=dtype))

    assert layout.format == stored
    assert len(layout.targets) == 4 * H3_DEPTH
    found = {target.stems: (target.in_features, target.out_features) for target in layout.targets}
    assert found[("lora_unet_blocks_2_attn_qkv_proj",)] == (H3_DIM, 3 * H3_INNER)
    assert found[("lora_unet_blocks_0_attn_out_proj",)] == (H3_INNER, H3_DIM)
    assert found[("lora_unet_blocks_1_mlp_fc1",)] == (H3_DIM, 2 * H3_FFN)
    assert found[("lora_unet_blocks_1_mlp_fc2",)] == (H3_FFN, H3_DIM)
    assert not [stems for stems in found if "refiner" in stems[0]]


@pytest.mark.parametrize("options, words", [
    ({"video": True}, "is the MiniMax-H3 video model"),
    ({"heads": 1}, "does not have the 6 output heads"),
    ({"descriptor": False}, "without its quantisation descriptor"),
    ({"dtype": "F8_E4M3"}, "as F8_E4M3"),
])
def test_another_model_of_the_same_publisher_and_an_unknown_storage_are_refused(adapter, tmp_path, options, words):
    assert words in refusal(adapter, minimax_h3_image_file(tmp_path / "h3.safetensors", **options))


def test_a_file_of_another_family_and_a_file_missing_a_block_are_refused(adapter, tmp_path):
    entries = {key: value for key, value in minimax_h3_image_entries().items() if not key.startswith("blocks.1.")}

    assert "is not a MiniMax-H3-Image diffusion model" in refusal(adapter, krea2_file(tmp_path / "krea.safetensors"))
    assert "misses main block 1 of its 3" in refusal(adapter, write_header_file(tmp_path / "gap.safetensors", entries))


def test_the_family_trains_only_with_its_training_lora(adapter, tmp_path):
    edits = ("family", "minimax_h3_image"), ("weights.denoiser.format", INT8_CONVROT)
    with pytest.raises(EngineError) as caught:
        adapter_for(load_edited(tmp_path, *edits))

    assert adapter.training_lora["file"] in caught.value.message
    assert adapter_for(load_edited(tmp_path, *edits, ("training.training_lora", TRAINING_LORA))) is adapter
    assert "minimax_h3_image" in FAMILIES and adapter.memory_presets == ()


def test_the_noise_levels_drawn_are_the_six_the_model_knows_each_as_often(adapter):
    drawn = adapter.sample_sigmas(6000, torch.Generator().manual_seed(0), None).tolist()

    counts = [drawn.count(level) for level in torch.tensor(LEVELS).tolist()]
    assert sum(counts) == 6000 and counts[-1] == 0
    assert all(850 < count < 1150 for count in counts[:-1])


@pytest.mark.parametrize("step", range(6))
def test_a_noise_level_rounded_to_bf16_goes_to_the_model_as_the_exact_level_and_its_next_one(adapter, step):
    seen = []

    def module(x, level, context, flow_map_target):
        seen.append((tuple(x.shape), level.item(), flow_map_target.item(), context.shape[1]))
        return x

    cond = SimpleNamespace(context=torch.zeros(2, 5, 4), mask=torch.tensor([[True] * 3 + [False] * 2, [True] * 5]))
    sigma = torch.full((2,), LEVELS[step]).to(torch.bfloat16)

    output = adapter.forward(module, torch.ones(2, 24, 4, 6), sigma, cond)

    exact = torch.tensor(LEVELS).tolist()
    assert output.shape == (2, 24, 4, 6)
    assert seen == [((1, 24, 1, 4, 6), exact[step], exact[step + 1], length) for length in (3, 5)]


def test_a_core_with_other_noise_levels_is_refused(adapter):
    block = torch.nn.Module()
    block.attn, block.mlp = torch.nn.Module(), torch.nn.Module()
    for owner, name in ((block.attn, "qkv_proj"), (block.attn, "out_proj"), (block.mlp, "fc1"), (block.mlp, "fc2")):
        setattr(owner, name, torch.nn.Linear(2, 2))
    module = torch.nn.Module()
    module.blocks = torch.nn.ModuleList([block])
    module.config = SimpleNamespace(in_channels=24, pdd_sigmas=LEVELS)
    adapter.check_contract(module)
    module.config.pdd_sigmas = (1.0, 0.5, 0.0)

    with pytest.raises(EngineError) as caught:
        adapter.check_contract(module)

    assert caught.value.error_class == "core_contract"


def test_the_export_names_the_architecture(adapter, tmp_path):
    assert adapter.export_metadata(load_edited(tmp_path, ("family", "minimax_h3_image")))["modelspec.architecture"] == "minimax-h3-image"
