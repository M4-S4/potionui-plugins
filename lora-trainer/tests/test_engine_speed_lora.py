import pytest
import torch
from torch import nn

from engine.errors import EngineError
from engine.speed_lora import attach

DIM = 4
FFN = 6
RANK = 2


class Projections(nn.Module):
    def __init__(self):
        super().__init__()
        self.qkv = nn.Linear(DIM, 3 * DIM, bias=False)
        self.o = nn.Linear(DIM, DIM, bias=False)
        self.ffn_up_gate = nn.Linear(DIM, 2 * FFN, bias=False)
        self.ffn_down = nn.Linear(FFN, DIM, bias=False)


class Block(nn.Module):
    def __init__(self):
        super().__init__()
        self.proj = Projections()


def make_blocks(count=3):
    torch.manual_seed(0)
    return nn.ModuleList(Block() for _ in range(count))


def pair(name, rows, columns, alpha=RANK, seed=1, rank=RANK):
    generator = torch.Generator().manual_seed(seed)
    return {
        f"{name}.lora_down.weight": torch.randn(rank, columns, generator=generator).to(torch.float16),
        f"{name}.lora_up.weight": torch.randn(rows, rank, generator=generator).to(torch.float16),
        f"{name}.alpha": torch.tensor(float(alpha)),
    }


def delta(state, name, x, strength=1.0):
    down = state[f"{name}.lora_down.weight"].float()
    up = state[f"{name}.lora_up.weight"].float()
    scale = state[f"{name}.alpha"].item() / down.shape[0] * strength
    return scale * (x @ down.T @ up.T)


def test_a_fused_qkv_pair_adds_its_scaled_product_to_the_projection_of_its_block():
    blocks = make_blocks()
    stem = "diffusion_model.layers.1.proj.qkv"
    state = pair(stem, 3 * DIM, DIM, alpha=1.0)
    x = torch.randn(5, DIM)
    plain = blocks[1].proj.qkv(x)

    undo = attach(blocks, state, 0.5)

    torch.testing.assert_close(blocks[1].proj.qkv(x), plain + delta(state, stem, x, 0.5))
    torch.testing.assert_close(blocks[0].proj.qkv(x), nn.functional.linear(x, blocks[0].proj.qkv.weight))
    undo()
    torch.testing.assert_close(blocks[1].proj.qkv(x), plain)


def test_separate_q_k_and_v_pairs_land_in_their_third_of_the_fused_projection():
    blocks = make_blocks()
    state = {}
    for seed, part in enumerate("qkv"):
        state |= pair(f"diffusion_model.layers.0.proj.{part}", DIM, DIM, seed=seed, rank=1 + seed)
    x = torch.randn(5, DIM)
    plain = blocks[0].proj.qkv(x)

    undo = attach(blocks, state, 1.0)

    parts = [delta(state, f"diffusion_model.layers.0.proj.{part}", x) for part in "qkv"]
    torch.testing.assert_close(blocks[0].proj.qkv(x), plain + torch.cat(parts, dim=-1))
    undo()


def test_a_speed_lora_rides_on_top_of_a_trained_wrapper_and_gives_it_back():
    blocks = make_blocks()
    trained = blocks[2].proj.o
    state = pair("diffusion_model.layers.2.proj.o", DIM, DIM)

    undo = attach(blocks, state, 1.0)
    assert blocks[2].proj.o is not trained
    undo()

    assert blocks[2].proj.o is trained


def test_the_speed_lora_keeps_the_dtype_of_the_projection_output():
    blocks = make_blocks().to(torch.bfloat16)
    undo = attach(blocks, pair("diffusion_model.layers.0.proj.ffn_down", DIM, FFN), 1.0)
    assert blocks[0].proj.ffn_down(torch.randn(2, FFN, dtype=torch.bfloat16)).dtype == torch.bfloat16
    undo()


@pytest.mark.parametrize("key", [
    "diffusion_model.layers.9.proj.o",
    "diffusion_model.layers.0.proj.gate",
    "diffusion_model.final.proj.o",
])
def test_a_key_outside_the_blocks_is_refused_and_nothing_is_attached(key):
    blocks = make_blocks()
    before = [block.proj.o for block in blocks]
    state = pair("diffusion_model.layers.0.proj.o", DIM, DIM) | pair(key, DIM, DIM)

    with pytest.raises(EngineError) as caught:
        attach(blocks, state, 1.0)

    assert caught.value.error_class == "weights"
    assert [block.proj.o for block in blocks] == before


def test_a_pair_missing_its_up_weight_is_refused():
    state = pair("diffusion_model.layers.0.proj.o", DIM, DIM)
    del state["diffusion_model.layers.0.proj.o.lora_up.weight"]
    with pytest.raises(EngineError):
        attach(make_blocks(), state, 1.0)
