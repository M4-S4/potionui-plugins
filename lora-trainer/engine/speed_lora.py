import re

import torch
from torch import nn

from .errors import EngineError
from .lora import ALPHA_SUFFIX, DOWN_SUFFIX, LORA_DTYPE, UP_SUFFIX, WEIGHTS_ERROR

KEY = re.compile(r"^diffusion_model\.layers\.(\d+)\.proj\.(\w+)\.(lora_down\.weight|lora_up\.weight|alpha)$")
FUSED = "qkv"
FUSED_PARTS = ("q", "k", "v")
SUFFIXES = (DOWN_SUFFIX, UP_SUFFIX, ALPHA_SUFFIX)


class SpeedPair(nn.Module):
    def __init__(self, down, up, alpha, strength):
        super().__init__()
        self.register_buffer("down", down.to(LORA_DTYPE), persistent=False)
        self.register_buffer("up", up.to(LORA_DTYPE), persistent=False)
        self.scale = float(alpha) / down.shape[0] * strength

    def forward(self, x):
        return self.scale * (x @ self.down.T @ self.up.T)


class SpeedWrapper(nn.Module):
    def __init__(self, base, pairs):
        super().__init__()
        self.base = base
        self.pairs = nn.ModuleList(pairs)

    def forward(self, x):
        output = self.base(x)
        lifted = x.to(LORA_DTYPE)
        delta = torch.cat([pair(lifted) for pair in self.pairs], dim=-1)
        return output + delta.to(output.dtype)


def _refuse(message, detail):
    raise EngineError(WEIGHTS_ERROR, f"the speed LoRA {message}", detail)


def _grouped(state):
    pairs = {}
    for key, tensor in state.items():
        found = KEY.match(key)
        if found is None:
            _refuse(f"holds the key {key}, outside the projections of the blocks", {"key": key})
        index, name, suffix = int(found[1]), found[2], found[3]
        pairs.setdefault((index, name), {})[suffix] = tensor
    for (index, name), parts in pairs.items():
        missing = [suffix for suffix in SUFFIXES if suffix not in parts]
        if missing:
            _refuse(f"misses {missing[0]} for layer {index} {name}", {"layer": index, "name": name})
    return pairs


def _targets(pairs, blocks):
    targets = {}
    for index, name in pairs:
        target = FUSED if name in FUSED_PARTS else name
        if index >= len(blocks) or not isinstance(getattr(blocks[index].proj, target, None), nn.Module):
            _refuse(f"names layer {index} {name}, which the model does not have", {"layer": index, "name": name})
        targets.setdefault((index, target), []).append(name)
    for (index, target), names in targets.items():
        if target == FUSED and names != [FUSED] and sorted(names) != sorted(FUSED_PARTS):
            _refuse(f"splits the attention of layer {index} without q, k and v", {"layer": index})
    return targets


def attach(blocks, state, strength):
    pairs = _grouped(state)
    targets = _targets(pairs, blocks)
    placed = []
    for (index, target), names in targets.items():
        ordered = [FUSED] if names == [FUSED] else list(FUSED_PARTS) if target == FUSED else names
        built = [SpeedPair(pairs[index, name][DOWN_SUFFIX], pairs[index, name][UP_SUFFIX], pairs[index, name][ALPHA_SUFFIX], strength) for name in ordered]
        parent = blocks[index].proj
        original = getattr(parent, target)
        weight = next(original.parameters(), None)
        wrapper = SpeedWrapper(original, built)
        if weight is not None:
            wrapper.pairs.to(weight.device)
        placed.append((parent, target, original, wrapper))
    for parent, target, _original, wrapper in placed:
        setattr(parent, target, wrapper)

    def undo():
        for parent, target, original, _wrapper in placed:
            setattr(parent, target, original)

    return undo
