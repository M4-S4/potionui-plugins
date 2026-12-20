import pytest
import torch

from src.platform.runtime.native.lora.apply import apply_loras
from test_lora_trainer_moss_contract import adapter, inject_everywhere  # noqa: F401
from test_lora_trainer_support import engine, tiny_inputs, tiny_moss  # noqa: F401

RANK = 4
SIGMA = torch.tensor([0.6])
STD = 0.2
TOLERANCE = {"rtol": 1e-4, "atol": 1e-5}


def wrapped_output(adapter, alpha, up_factor=1.0):
    model = tiny_moss()
    injection = inject_everywhere(adapter, model, RANK, alpha, std=STD)
    with torch.no_grad():
        for pair_up in injection.parameters()[1::2]:
            pair_up.mul_(up_factor)
        x, context = tiny_inputs()
        return model(x, SIGMA, context), injection


def merged_output(state, strength):
    model = tiny_moss()
    patched, unmatched = apply_loras(model, [(state, strength)])
    assert (patched, unmatched) == (12, [])
    x, context = tiny_inputs()
    with torch.no_grad():
        return model(x, SIGMA, context)


@pytest.mark.parametrize("alpha", [4.0, 2.0, 16.0])
def test_the_core_loader_reproduces_the_trained_model_for_any_alpha(adapter, alpha):
    trained, injection = wrapped_output(adapter, alpha)
    x, context = tiny_inputs()
    with torch.no_grad():
        base = tiny_moss()(x, SIGMA, context)
    assert (trained - base).abs().max() > 1e-2
    torch.testing.assert_close(merged_output(injection.state_dict(), 1.0), trained, **TOLERANCE)


def test_strength_one_half_in_the_core_loader_halves_the_trained_delta(adapter):
    trained, injection = wrapped_output(adapter, 2.0)
    halved, _injection = wrapped_output(adapter, 2.0, up_factor=0.5)
    assert not torch.allclose(halved, trained, **TOLERANCE)
    torch.testing.assert_close(merged_output(injection.state_dict(), 0.5), halved, **TOLERANCE)


def test_a_lokr_run_keeps_lora_on_the_fused_attention_and_the_core_loader_reproduces_it(adapter):
    model = tiny_moss()
    injection = inject_everywhere(adapter, model, RANK, 2.0, std=STD, kind="lokr")
    x, context = tiny_inputs()
    with torch.no_grad():
        trained = model(x, SIGMA, context)
        base = tiny_moss()(x, SIGMA, context)
    state = injection.state_dict()

    assert any(key.endswith(".lokr_w1") for key in state) and any(key.endswith("_q.lora_up.weight") for key in state)
    assert (trained - base).abs().max() > 1e-2
    torch.testing.assert_close(merged_output(state, 1.0), trained, **TOLERANCE)
