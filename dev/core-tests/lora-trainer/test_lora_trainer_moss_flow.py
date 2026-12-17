import importlib

import pytest
import torch

from test_lora_trainer_moss_contract import adapter, inject_everywhere  # noqa: F401
from test_lora_trainer_support import engine, tiny_inputs, tiny_moss  # noqa: F401

SIGMA = 0.4


def conditioning(context, lengths):
    mask = torch.arange(context.shape[1])[None, :] < torch.tensor(lengths)[:, None]
    return importlib.import_module("engine.families").Conditioning(context=context, mask=mask)


def train_step(adapter, model, injection, batch, lengths):
    x, context = tiny_inputs(batch=batch)
    output = adapter.forward(model, x, torch.full((batch,), SIGMA), conditioning(context, lengths))
    output.pow(2).mean().backward()
    return output.detach(), [parameter.grad for parameter in injection.parameters()]


@pytest.mark.parametrize("lengths", [[5], [5, 3]])
def test_backward_through_the_adapter_reaches_every_lora_pair_and_no_base_weight(adapter, lengths):
    model = tiny_moss()
    injection = inject_everywhere(adapter, model, 4, 4.0)
    _output, gradients = train_step(adapter, model, injection, len(lengths), lengths)
    assert len(gradients) == 36
    assert all(gradient is not None and torch.isfinite(gradient).all() and gradient.abs().sum() > 0 for gradient in gradients)
    trained = {id(parameter) for parameter in injection.parameters()}
    base = [parameter for parameter in model.parameters() if id(parameter) not in trained]
    assert base and all(parameter.grad is None for parameter in base)


def test_the_two_samples_of_a_batch_see_only_their_own_valid_text_tokens(adapter):
    model = tiny_moss()
    x, context = tiny_inputs(batch=2)
    garbage = context.clone()
    garbage[1, 3:] = 100.0
    with torch.no_grad():
        clean = adapter.forward(model, x, torch.full((2,), SIGMA), conditioning(context, [5, 3]))
        noisy = adapter.forward(model, x, torch.full((2,), SIGMA), conditioning(garbage, [5, 3]))
    assert torch.equal(clean, noisy)


def test_gradient_checkpointing_gives_the_same_outputs_and_lora_gradients(adapter):
    plain_model = tiny_moss()
    plain = train_step(adapter, plain_model, inject_everywhere(adapter, plain_model, 4, 4.0), 2, [5, 3])
    checked_model = tiny_moss()
    injection = inject_everywhere(adapter, checked_model, 4, 4.0)
    importlib.import_module("engine.memory").enable_checkpointing(adapter.blocks(checked_model))
    checked = train_step(adapter, checked_model, injection, 2, [5, 3])
    torch.testing.assert_close(checked[0], plain[0], rtol=0, atol=0)
    for found, expected in zip(checked[1], plain[1]):
        torch.testing.assert_close(found, expected, rtol=0, atol=0)


def test_one_euler_step_to_sigma_zero_along_the_exact_target_gives_back_the_clean_latents(adapter):
    latents, _context = tiny_inputs(seed=1, batch=3)
    noise, _context = tiny_inputs(seed=2, batch=3)
    sigma = torch.tensor([0.05, 0.5, 1.0])
    noisy = adapter.noisy_input(latents, noise, sigma)
    torch.testing.assert_close(noisy - sigma.view(-1, 1, 1, 1) * adapter.target(latents, noise), latents, rtol=0, atol=1e-5)
