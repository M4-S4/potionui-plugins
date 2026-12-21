import importlib

import pytest
import torch

from src.platform.runtime.native.arch.flux.model import Flux
from src.platform.runtime.native.kernels import pick_operations
from src.platform.runtime.native.lora.apply import apply_loras
from src.platform.runtime.native.lora.key_mapping import map_lora_keys
from test_lora_trainer_support import engine  # noqa: F401

HIDDEN, HEADS, DOUBLES, SINGLES, TEXT, CHANNELS, RATIO = 64, 2, 2, 3, 48, 8, 3.0
MLP = int(HIDDEN * RATIO)
TINY_KLEIN_CONFIG = {
    "image_model": "flux2", "in_channels": CHANNELS, "out_channels": CHANNELS, "hidden_size": HIDDEN,
    "context_in_dim": TEXT, "num_heads": HEADS, "depth": DOUBLES, "depth_single_blocks": SINGLES,
    "axes_dim": [8, 8, 8, 8], "mlp_ratio": RATIO, "theta": 2000, "patch_size": 1, "qkv_bias": False,
    "guidance_embed": False,
}
RANK = 4
SIGMA = torch.tensor([0.6])
TOLERANCE = {"rtol": 1e-4, "atol": 1e-5}
TARGETS = DOUBLES * 8 + SINGLES * 2


def tiny_klein(seed=0):
    model = Flux.from_config(TINY_KLEIN_CONFIG, pick_operations(torch.float32, torch.float32))
    generator = torch.Generator().manual_seed(seed)
    with torch.no_grad():
        for name, parameter in model.named_parameters():
            if "norm" in name and name.endswith("scale"):
                parameter.copy_(torch.rand(parameter.shape, generator=generator) + 0.5)
            else:
                parameter.copy_(torch.randn(parameter.shape, generator=generator) * 0.05)
    return model.eval().requires_grad_(False)


def tiny_inputs(seed=0, batch=1, side=4, length=5):
    generator = torch.Generator().manual_seed(seed)
    x = torch.randn(batch, CHANNELS, side, side, generator=generator)
    context = torch.randn(batch, length, TEXT, generator=generator)
    return x, context


@pytest.fixture
def adapter(engine):
    return importlib.import_module("engine.families").get("flux2_klein")


def conditioning(context, mask=None):
    families = importlib.import_module("engine.families")
    return families.Conditioning(context, torch.ones(context.shape[:2], dtype=torch.bool) if mask is None else mask)


def inject_everywhere(adapter, model, rank=RANK, alpha=2.0, seed=0, std=0.2, kind="lora"):
    injection = importlib.import_module("engine.lora").inject(adapter.lora_targets(model), rank, alpha, kind=kind, factor=4)
    generator = torch.Generator().manual_seed(seed)
    with torch.no_grad():
        for parameter in injection.parameters():
            parameter.copy_(torch.randn(parameter.shape, generator=generator) * std)
    return injection


def test_the_targets_are_every_projection_of_both_block_kinds_with_the_widths_of_the_model(adapter):
    model = tiny_klein()
    found = {target.stems[0]: (target.in_features, target.out_features) for target in adapter.lora_targets(model)}

    assert len(found) == TARGETS
    assert found["lora_unet_double_blocks_1_txt_attn_qkv"] == (HIDDEN, 3 * HIDDEN)
    assert found["lora_unet_double_blocks_0_img_mlp_0"] == (HIDDEN, 2 * MLP)
    assert found["lora_unet_double_blocks_0_img_mlp_2"] == (MLP, HIDDEN)
    assert found["lora_unet_single_blocks_2_linear1"] == (HIDDEN, 3 * HIDDEN + 2 * MLP)
    assert found["lora_unet_single_blocks_2_linear2"] == (HIDDEN + MLP, HIDDEN)


def test_the_blocks_are_the_double_then_the_single_blocks(adapter):
    model = tiny_klein()

    assert list(adapter.blocks(model)) == [*model.double_blocks, *model.single_blocks]


def test_a_model_without_single_blocks_is_a_core_contract_error(adapter):
    model = tiny_klein()
    del model.single_blocks
    with pytest.raises(importlib.import_module("engine.errors").EngineError) as caught:
        adapter.blocks(model)
    assert caught.value.error_class == "core_contract"
    assert "single_blocks" in caught.value.message


@pytest.mark.parametrize("kind", ["lora", "lokr"])
def test_the_core_loader_maps_every_exported_key_and_reproduces_the_trained_model(adapter, kind):
    model = tiny_klein()
    injection = inject_everywhere(adapter, model, kind=kind)
    x, context = tiny_inputs()
    with torch.no_grad():
        trained = adapter.forward(model, x, SIGMA, conditioning(context))
        base = tiny_klein()(x, SIGMA, context)
    state = injection.state_dict()

    mapped, unmatched = map_lora_keys(state, tiny_klein())
    merged = tiny_klein()
    patched, missed = apply_loras(merged, [(state, 1.0)])
    with torch.no_grad():
        reproduced = merged(x, SIGMA, context)

    assert unmatched == [] and missed == []
    assert len(mapped) == TARGETS and patched == TARGETS
    assert all(key.split(".")[-1] in ("lokr_w1", "lokr_w2_a", "lokr_w2_b", "alpha") for key in state) == (kind == "lokr")
    assert (trained - base).abs().max() > 1e-2
    torch.testing.assert_close(reproduced, trained, **TOLERANCE)


def test_the_flow_loss_reaches_every_lora_pair_and_no_weight_of_the_model(adapter):
    model = tiny_klein()
    injection = importlib.import_module("engine.lora").inject(adapter.lora_targets(model), RANK, 2.0)
    with torch.no_grad():
        for parameter in injection.parameters()[1::2]:
            parameter.normal_(std=0.05)
    latents, context = tiny_inputs()
    noise = torch.randn_like(latents)
    sigma = torch.tensor([0.4])
    output = adapter.forward(model, adapter.noisy_input(latents, noise, sigma), sigma, conditioning(context))
    torch.nn.functional.mse_loss(output, adapter.target(latents, noise)).backward()

    assert all(parameter.grad is not None and parameter.grad.abs().sum() > 0 for parameter in injection.parameters())
    assert all(parameter.grad is None for parameter in model.parameters() if not parameter.requires_grad)


def test_checkpointed_blocks_give_the_same_loss_and_gradients(adapter):
    memory = importlib.import_module("engine.memory")

    def gradients(checkpointed):
        model = tiny_klein()
        injection = inject_everywhere(adapter, model, std=0.05)
        restore = memory.enable_checkpointing(adapter.blocks(model)) if checkpointed else None
        wrapped = [isinstance(block, memory.CheckpointedBlock) for block in (*model.double_blocks, *model.single_blocks)]
        assert wrapped == [checkpointed] * (DOUBLES + SINGLES)
        latents, context = tiny_inputs()
        output = adapter.forward(model, latents, SIGMA, conditioning(context))
        output.square().mean().backward()
        if restore:
            restore()
        return [parameter.grad.clone() for parameter in injection.parameters()]

    plain, checked = gradients(False), gradients(True)
    for left, right in zip(plain, checked):
        torch.testing.assert_close(left, right)


def test_trimming_the_padding_of_the_text_leaves_the_prediction_unchanged(adapter):
    model = tiny_klein()
    x, context = tiny_inputs(length=5)
    padded = torch.cat((context, torch.randn(1, 7, TEXT)), dim=1)
    mask = torch.cat((torch.ones(1, 5, dtype=torch.bool), torch.zeros(1, 7, dtype=torch.bool)), dim=1)
    with torch.no_grad():
        short = adapter.forward(model, x, SIGMA, conditioning(context))
        long = adapter.forward(model, x, SIGMA, conditioning(padded, mask))
    torch.testing.assert_close(long, short, **TOLERANCE)


def test_a_sample_is_the_same_for_the_same_seed_and_changes_with_the_guidance(adapter):
    model = tiny_klein()
    _, context = tiny_inputs()
    cond, uncond = conditioning(context), conditioning(torch.zeros_like(context))
    shape = (1, CHANNELS, 4, 4)

    first = adapter.sample(model, cond, uncond, shape, 4, 4.0, 2.02, 7)
    again = adapter.sample(model, cond, uncond, shape, 4, 4.0, 2.02, 7)
    unguided = adapter.sample(model, cond, uncond, shape, 4, 1.0, 2.02, 7)

    assert first.shape == shape
    torch.testing.assert_close(first, again)
    assert (first - unguided).abs().max() > 1e-4
