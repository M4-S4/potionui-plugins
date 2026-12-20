import importlib

import pytest
import torch

from test_lora_trainer_support import DEPTH, DIM, FFN, engine, tiny_moss  # noqa: F401

PROJECTIONS = (("o", DIM, DIM), ("ffn_up_gate", DIM, 2 * FFN), ("ffn_down", FFN, DIM))


@pytest.fixture
def adapter(engine):
    return importlib.import_module("engine.families").get("moss_image")


def inject_everywhere(adapter, model, rank, alpha, seed=0, std=0.05, kind="lora"):
    injection = importlib.import_module("engine.lora").inject(adapter.lora_targets(model), rank, alpha, kind=kind, factor=4)
    generator = torch.Generator().manual_seed(seed)
    with torch.no_grad():
        for parameter in injection.parameters():
            parameter.copy_(torch.randn(parameter.shape, generator=generator) * std)
    return injection


def test_the_blocks_of_the_tiny_model_are_its_three_layers(adapter):
    model = tiny_moss()
    blocks = adapter.blocks(model)
    assert blocks is model.layers
    assert len(blocks) == DEPTH


def test_the_lora_targets_cover_the_four_projections_of_every_block_with_the_loader_stems(adapter):
    model = tiny_moss()
    targets = adapter.lora_targets(model)
    expected = []
    for index, block in enumerate(model.layers):
        stem = f"lora_unet_layers_{index}_proj_"
        expected.append((block.proj, "qkv", "fused_qkv", DIM, 3 * DIM, tuple(stem + part for part in "qkv")))
        expected.extend((block.proj, name, "linear", width_in, width_out, (stem + name,)) for name, width_in, width_out in PROJECTIONS)
    found = [(t.parent, t.name, t.kind, t.in_features, t.out_features, t.stems) for t in targets]
    assert len(targets) == 12
    assert sum(len(t.stems) for t in targets) == 18
    assert found == expected


def test_check_contract_accepts_the_tiny_model(adapter):
    assert adapter.check_contract(tiny_moss()) is None


def test_a_block_that_lost_its_output_projection_is_a_core_contract_error_naming_it_and_the_block(adapter):
    model = tiny_moss()
    del model.layers[1].proj["o"]
    with pytest.raises(importlib.import_module("engine.errors").EngineError) as caught:
        adapter.check_contract(model)
    assert caught.value.error_class == "core_contract"
    assert "'o'" in caught.value.message
    assert "block 1" in caught.value.message
    assert caught.value.detail == {"block": 1, "attribute": "proj.o"}


@pytest.mark.parametrize("attribute", ["layers", "cfg"])
def test_a_model_without_blocks_or_settings_is_a_core_contract_error_naming_the_attribute(adapter, attribute):
    model = tiny_moss()
    delattr(model, attribute)
    with pytest.raises(importlib.import_module("engine.errors").EngineError) as caught:
        adapter.check_contract(model)
    assert caught.value.error_class == "core_contract"
    assert attribute in caught.value.message


FORWARDS = {
    "attention_mask": lambda x, timestep, context, skip_layers=None, **kwargs: None,
    "skip_layers": lambda x, timestep, context, attention_mask=None, **kwargs: None,
}


@pytest.mark.parametrize("argument", FORWARDS)
def test_a_forward_that_no_longer_names_an_argument_the_adapter_passes_is_a_core_contract_error(adapter, argument):
    model = tiny_moss()
    model.forward = FORWARDS[argument]
    with pytest.raises(importlib.import_module("engine.errors").EngineError) as caught:
        adapter.check_contract(model)
    assert caught.value.error_class == "core_contract"
    assert argument in caught.value.message
    assert caught.value.detail == {"attribute": f"forward.{argument}"}


def test_blocks_refuses_a_model_that_breaks_the_contract_instead_of_handing_its_layers_over(adapter):
    model = tiny_moss()
    del model.layers[2].proj["ffn_down"]
    with pytest.raises(importlib.import_module("engine.errors").EngineError) as caught:
        adapter.blocks(model)
    assert caught.value.detail == {"block": 2, "attribute": "proj.ffn_down"}


def test_the_latent_shape_has_the_input_channels_of_the_denoiser_and_one_cell_per_16_pixels(adapter):
    assert adapter.latent_shape(tiny_moss(), 2, 64, 48) == (2, tiny_moss().cfg.in_channels, 4, 3)
