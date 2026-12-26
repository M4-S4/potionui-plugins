import pytest
import torch
from torch import nn

from engine.errors import EngineError
from engine.lora import KIND_LINEAR, Target, inject
from engine.training_lora import attach

DIM, WIDE, RANK = 4, 6, 2


class Attention(nn.Module):
    def __init__(self):
        super().__init__()
        self.qkv_proj = nn.Linear(DIM, WIDE, bias=False)


class Block(nn.Module):
    def __init__(self):
        super().__init__()
        self.attn = Attention()


class Model(nn.Module):
    def __init__(self):
        super().__init__()
        torch.manual_seed(0)
        self.blocks = nn.ModuleList(Block() for _ in range(2))
        self.forgotten = 0
        self.requires_grad_(False)

    def release_derived_caches(self):
        self.forgotten += 1


def pair(path, columns=DIM, rows=WIDE, seed=1):
    generator = torch.Generator().manual_seed(seed)
    return {
        f"diffusion_model.{path}.lora_A.weight": torch.randn(RANK, columns, generator=generator),
        f"diffusion_model.{path}.lora_B.weight": torch.randn(rows, RANK, generator=generator),
    }


PATH = "blocks.1.attn.qkv_proj"
X = torch.arange(8.0).view(2, DIM)


def added(state, strength):
    down, up = (state[f"diffusion_model.{PATH}.lora_{part}.weight"] for part in "AB")
    return strength * (X @ down.T @ up.T)


def test_the_training_lora_adds_its_product_at_its_strength_to_the_layer_it_names():
    model, state = Model(), pair(PATH)
    plain = model.blocks[1].attn.qkv_proj(X)
    other = model.blocks[0].attn.qkv_proj(X)

    attach(model, state, 0.5)

    torch.testing.assert_close(model.blocks[1].attn.qkv_proj(X), plain + added(state, 0.5))
    torch.testing.assert_close(model.blocks[0].attn.qkv_proj(X), other)


def test_switched_off_it_leaves_the_model_as_it_was_and_the_caches_of_the_model_are_dropped_both_ways():
    model = Model()
    plain = model.blocks[1].attn.qkv_proj(X)
    frozen = attach(model, pair(PATH), 1.0)

    with frozen.disabled():
        off, forgotten = model.blocks[1].attn.qkv_proj(X), model.forgotten

    torch.testing.assert_close(off, plain)
    assert (forgotten, model.forgotten) == (1, 2)
    assert (model.blocks[1].attn.qkv_proj(X) - plain).abs().max() > 0


def test_it_sits_under_the_trained_lora_is_never_trained_and_stays_out_of_what_is_saved():
    model = Model()
    attention = model.blocks[1].attn
    injection = inject([Target(attention, "qkv_proj", KIND_LINEAR, DIM, WIDE, ("stem",))], RANK, RANK)
    before = set(injection.state_dict())
    plain = attention.qkv_proj(X)
    state = pair(PATH)

    attach(model, state, 1.0)
    output = attention.qkv_proj(X)
    output.square().sum().backward()

    torch.testing.assert_close(output, plain + added(state, 1.0))
    assert set(injection.state_dict()) == before
    assert [name for name, parameter in model.named_parameters() if parameter.grad is not None and "lora" in name] == []
    assert all(parameter.grad is not None for parameter in injection.parameters())


def test_its_weights_are_buffers_of_the_block_so_that_they_follow_a_block_kept_in_ram():
    model = Model()

    attach(model, pair(PATH), 1.0)

    assert [tuple(buffer.shape) for buffer in model.blocks[1].buffers()] == [(RANK, DIM), (WIDE, RANK)]
    assert not list(model.blocks[0].buffers())


@pytest.mark.parametrize("state, words", [
    ({**pair(PATH), "diffusion_model.blocks.0.alpha": torch.ones(1)}, "holds the unknown key"),
    (dict(list(pair(PATH).items())[:1]), "has no matching pair"),
    (pair("blocks.7.attn.qkv_proj"), "which the model does not have"),
    (pair("blocks.0.attn.missing"), "which the model does not have"),
    (pair(PATH, columns=DIM + 1), "is made for 5 to 6"),
])
def test_a_file_that_does_not_fit_the_model_is_refused_and_nothing_is_attached(state, words):
    model = Model()
    with pytest.raises(EngineError) as caught:
        attach(model, state, 1.0)

    assert words in caught.value.message
    assert all(isinstance(block.attn.qkv_proj, nn.Linear) for block in model.blocks)
