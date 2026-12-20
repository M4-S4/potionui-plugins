import contextlib
import math
from dataclasses import dataclass

import torch
from torch import nn

from .errors import EngineError

LORA_DTYPE = torch.float32
KAIMING_A = math.sqrt(5)
KIND_LINEAR = "linear"
KIND_FUSED_QKV = "fused_qkv"
FUSED_PARTS = 3
STEM_COUNTS = {KIND_LINEAR: 1, KIND_FUSED_QKV: FUSED_PARTS}
DOWN_SUFFIX = "lora_down.weight"
UP_SUFFIX = "lora_up.weight"
ALPHA_SUFFIX = "alpha"
WEIGHTS_ERROR = "weights"


class LoraPair(nn.Module):
    def __init__(self, in_features, out_features, rank):
        super().__init__()
        self.down = nn.Linear(in_features, rank, bias=False, dtype=LORA_DTYPE)
        self.up = nn.Linear(rank, out_features, bias=False, dtype=LORA_DTYPE)
        nn.init.kaiming_uniform_(self.down.weight, a=KAIMING_A)
        nn.init.zeros_(self.up.weight)

    def forward(self, x):
        return self.up(self.down(x))


def _squared_product_norm(up, down):
    return ((up.T @ up) * (down @ down.T)).sum()


def rank_mask(sigma, rank, minimum):
    kept = minimum + math.floor((rank - minimum) * (1 - float(sigma)))
    return (torch.arange(rank) < kept).to(LORA_DTYPE)


class _LoraWrapper(nn.Module):
    def __init__(self, base, rank, alpha):
        super().__init__()
        self.base = base
        self.alpha = float(alpha)
        self.scale = self.alpha / rank
        self.mask = None
        self.enabled = True

    def masked(self, hidden):
        return hidden if self.mask is None else hidden * self.mask

    def forward(self, x):
        output = self.base(x)
        if not self.enabled:
            return output
        delta = self.delta(x.to(LORA_DTYPE))
        return output + (self.scale * delta).to(output.dtype)

    def squared_norm(self):
        return sum(_squared_product_norm(pair.up.weight, pair.down.weight) for pair in self.pairs()) * self.scale**2


class LoraLinear(_LoraWrapper):
    def __init__(self, base, in_features, out_features, rank, alpha):
        super().__init__(base, rank, alpha)
        pair = LoraPair(in_features, out_features, rank)
        self.down = pair.down
        self.up = pair.up

    def pairs(self):
        return [self]

    def delta(self, x):
        return self.up(self.masked(self.down(x)))


class FusedQkvLora(_LoraWrapper):
    def __init__(self, base, in_features, dim, rank, alpha):
        super().__init__(base, rank, alpha)
        self.q = LoraPair(in_features, dim, rank)
        self.k = LoraPair(in_features, dim, rank)
        self.v = LoraPair(in_features, dim, rank)

    def pairs(self):
        return [self.q, self.k, self.v]

    def delta(self, x):
        return torch.cat([pair.up(self.masked(pair.down(x))) for pair in self.pairs()], dim=-1)


@dataclass(frozen=True)
class Target:
    parent: nn.Module
    name: str
    kind: str
    in_features: int
    out_features: int
    stems: tuple


def _check(targets):
    seen = set()
    for target in targets:
        if target.kind not in STEM_COUNTS:
            raise ValueError(f"unknown target kind {target.kind!r}")
        if len(target.stems) != STEM_COUNTS[target.kind]:
            raise ValueError(f"target {target.name!r} of kind {target.kind!r} needs {STEM_COUNTS[target.kind]} stems")
        if target.kind == KIND_FUSED_QKV and target.out_features % FUSED_PARTS:
            raise ValueError(f"fused target {target.name!r} has {target.out_features} output features, not a multiple of 3")
        for stem in target.stems:
            if stem in seen:
                raise ValueError(f"duplicate stem {stem!r}")
            seen.add(stem)


def _wrap(target, base, rank, alpha):
    if target.kind == KIND_LINEAR:
        return LoraLinear(base, target.in_features, target.out_features, rank, alpha)
    return FusedQkvLora(base, target.in_features, target.out_features // FUSED_PARTS, rank, alpha)


def inject(targets, rank, alpha, device=None):
    targets = list(targets)
    _check(targets)
    entries = []
    for target in targets:
        original = getattr(target.parent, target.name)
        wrapper = _wrap(target, original, rank, alpha)
        for parameter in original.parameters():
            parameter.requires_grad_(False)
        entries.append((target, original, wrapper))
    for target, _original, wrapper in entries:
        setattr(target.parent, target.name, wrapper)
    injection = Injection(entries)
    if device is not None:
        injection.to(device)
    return injection


class Injection:
    def __init__(self, entries):
        self._entries = entries
        self._removed = False

    def _slots(self):
        for target, _original, wrapper in self._entries:
            for stem, pair in zip(target.stems, wrapper.pairs()):
                yield stem, pair, wrapper.alpha

    def parameters(self):
        return [parameter for _stem, pair, _alpha in self._slots() for parameter in (pair.down.weight, pair.up.weight)]

    def squared_norm(self):
        return sum(wrapper.squared_norm() for _target, _original, wrapper in self._entries)

    @contextlib.contextmanager
    def disabled(self):
        wrappers = [wrapper for _target, _original, wrapper in self._entries]
        for wrapper in wrappers:
            wrapper.enabled = False
        try:
            yield
        finally:
            for wrapper in wrappers:
                wrapper.enabled = True

    def limit_rank(self, mask):
        for _target, _original, wrapper in self._entries:
            wrapper.mask = None if mask is None else mask.to(wrapper.pairs()[0].down.weight.device)

    def state_dict(self):
        state = {}
        for stem, pair, alpha in self._slots():
            state[f"{stem}.{DOWN_SUFFIX}"] = pair.down.weight.detach().to("cpu", LORA_DTYPE, copy=True)
            state[f"{stem}.{UP_SUFFIX}"] = pair.up.weight.detach().to("cpu", LORA_DTYPE, copy=True)
            state[f"{stem}.{ALPHA_SUFFIX}"] = torch.tensor(alpha, dtype=LORA_DTYPE)
        return state

    def load_state_dict(self, state):
        expected = self.state_dict()
        missing = sorted(set(expected) - set(state))
        if missing:
            raise EngineError(WEIGHTS_ERROR, f"LoRA weights miss the key {missing[0]}", {"missing": missing})
        unexpected = sorted(set(state) - set(expected))
        if unexpected:
            raise EngineError(WEIGHTS_ERROR, f"LoRA weights hold the unexpected key {unexpected[0]}", {"unexpected": unexpected})
        for key, tensor in expected.items():
            if tuple(state[key].shape) != tuple(tensor.shape):
                raise EngineError(
                    WEIGHTS_ERROR,
                    f"LoRA weight {key} has shape {list(state[key].shape)}, expected {list(tensor.shape)}",
                    {"key": key},
                )
            if key.endswith(f".{ALPHA_SUFFIX}") and state[key].item() != tensor.item():
                raise EngineError(
                    WEIGHTS_ERROR,
                    f"LoRA weight {key} is {state[key].item()}, expected {tensor.item()}",
                    {"key": key},
                )
        with torch.no_grad():
            for stem, pair, _alpha in self._slots():
                pair.down.weight.copy_(state[f"{stem}.{DOWN_SUFFIX}"])
                pair.up.weight.copy_(state[f"{stem}.{UP_SUFFIX}"])

    def remove(self):
        if self._removed:
            return
        for target, original, _wrapper in self._entries:
            setattr(target.parent, target.name, original)
        self._removed = True

    def to(self, device):
        for _stem, pair, _alpha in self._slots():
            pair.down.to(device)
            pair.up.to(device)
        return self
