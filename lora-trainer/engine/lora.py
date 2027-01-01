import contextlib
import math
from dataclasses import dataclass

import torch
from torch import nn

from .config import AUTO_FACTOR, COMPUTE_FLOAT32, COMPUTE_MODEL, LORA_KINDS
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
W1_SUFFIX = "lokr_w1"
W2_A_SUFFIX = "lokr_w2_a"
W2_B_SUFFIX = "lokr_w2_b"
WEIGHTS_ERROR = "weights"
KIND_LORA, KIND_LOKR = LORA_KINDS


class _DownUp:
    def tensors(self):
        return {DOWN_SUFFIX: self.down.weight, UP_SUFFIX: self.up.weight}

    def product_norm(self):
        return _squared_product_norm(self.up.weight, self.down.weight)

    def movable(self):
        return (self.down, self.up)


class LoraPair(_DownUp, nn.Module):
    def __init__(self, in_features, out_features, rank):
        super().__init__()
        self.down = nn.Linear(in_features, rank, bias=False, dtype=LORA_DTYPE)
        self.up = nn.Linear(rank, out_features, bias=False, dtype=LORA_DTYPE)
        nn.init.kaiming_uniform_(self.down.weight, a=KAIMING_A)
        nn.init.zeros_(self.up.weight)

    def forward(self, x):
        return self.up(self.down(x))


def factorization(dimension, factor=AUTO_FACTOR):
    if factor > 0 and dimension % factor == 0:
        return tuple(sorted((factor, dimension // factor)))
    limit = dimension if factor < 0 else factor
    small, large = 1, dimension
    while small < large:
        candidate = small + 1
        while dimension % candidate:
            candidate += 1
        if candidate + dimension // candidate > small + large or candidate > limit:
            break
        small, large = candidate, dimension // candidate
    return tuple(sorted((small, large)))


class LokrPair(nn.Module):
    def __init__(self, in_features, out_features, rank, factor):
        super().__init__()
        in_small, in_large = factorization(in_features, factor)
        out_small, out_large = factorization(out_features, factor)
        self.shape = (in_small, in_large, out_features)
        self.rank = min(rank, in_large, out_large)
        self.w1 = nn.Parameter(torch.empty(out_small, in_small, dtype=LORA_DTYPE))
        self.w2_a = nn.Parameter(torch.zeros(out_large, self.rank, dtype=LORA_DTYPE))
        self.w2_b = nn.Parameter(torch.empty(self.rank, in_large, dtype=LORA_DTYPE))
        nn.init.kaiming_uniform_(self.w1, a=KAIMING_A)
        nn.init.kaiming_uniform_(self.w2_b, a=KAIMING_A)

    def tensors(self):
        return {W1_SUFFIX: self.w1, W2_A_SUFFIX: self.w2_a, W2_B_SUFFIX: self.w2_b}

    def product_norm(self):
        return self.w1.square().sum() * _squared_product_norm(self.w2_a, self.w2_b)

    def movable(self):
        return (self,)

    def delta(self, x, mask):
        in_small, in_large, out_features = self.shape
        inner = self.w2_b if mask is None else self.w2_b * mask[: self.rank, None]
        w2 = self.w2_a @ inner
        grid = x.reshape(*x.shape[:-1], in_small, in_large)
        return (self.w1 @ grid @ w2.T).reshape(*x.shape[:-1], out_features)


def _squared_product_norm(up, down):
    return ((up.T @ up) * (down @ down.T)).sum()


def rank_mask(sigma, rank, minimum):
    kept = minimum + math.floor((rank - minimum) * (1 - float(sigma)))
    return (torch.arange(rank) < kept).to(LORA_DTYPE)


class WrappedLinear(nn.Module):
    @property
    def in_features(self):
        return self.base.in_features

    @property
    def out_features(self):
        return self.base.out_features

    @contextlib.contextmanager
    def prepared_linear(self, _sample):
        yield self


class _LoraWrapper(WrappedLinear):
    def __init__(self, base, rank, alpha):
        super().__init__()
        self.base = base
        self.alpha = float(alpha)
        self.scale = self.alpha / rank
        self.mask = None
        self.enabled = True
        self.compute = COMPUTE_FLOAT32

    def masked(self, hidden):
        return hidden if self.mask is None else hidden * self.mask

    def forward(self, x):
        output = self.base(x)
        if not self.enabled:
            return output
        if self.compute == COMPUTE_MODEL:
            return self.added(output, x)
        delta = self.delta(x.to(LORA_DTYPE))
        return output + (self.scale * delta).to(output.dtype)

    def added(self, output, x):
        dtype = output.dtype
        downs, ups = zip(*(pair.tensors().values() for pair in self.pairs()))
        down, up = torch.cat(downs), torch.block_diag(*ups)
        if self.mask is not None:
            down = down * self.mask.repeat(len(downs))[:, None]
        hidden = nn.functional.linear(x.to(dtype), down.to(dtype))
        flat = torch.addmm(output.flatten(0, -2), hidden.flatten(0, -2), up.to(dtype).T, alpha=self.scale)
        return flat.view(output.shape)

    def squared_norm(self):
        return sum(pair.product_norm() for pair in self.pairs()) * self.scale**2


class LoraLinear(_DownUp, _LoraWrapper):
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


class LokrLinear(_LoraWrapper):
    def __init__(self, base, in_features, out_features, rank, alpha, factor=AUTO_FACTOR):
        pair = LokrPair(in_features, out_features, rank, factor)
        super().__init__(base, pair.rank, alpha)
        self.pair = pair

    def pairs(self):
        return [self.pair]

    def delta(self, x):
        return self.pair.delta(x, self.mask)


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


def _wrap(target, base, rank, alpha, kind, factor):
    if target.kind == KIND_LINEAR and kind == KIND_LOKR:
        return LokrLinear(base, target.in_features, target.out_features, rank, alpha, factor)
    if target.kind == KIND_LINEAR:
        return LoraLinear(base, target.in_features, target.out_features, rank, alpha)
    return FusedQkvLora(base, target.in_features, target.out_features // FUSED_PARTS, rank, alpha)


def inject(targets, rank, alpha, device=None, kind=KIND_LORA, factor=AUTO_FACTOR, compute=COMPUTE_FLOAT32):
    targets = list(targets)
    _check(targets)
    entries = []
    for target in targets:
        original = getattr(target.parent, target.name)
        wrapper = _wrap(target, original, rank, alpha, kind, factor)
        wrapper.compute = compute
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
        return [parameter for _stem, pair, _alpha in self._slots() for parameter in pair.tensors().values()]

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
            wrapper.mask = None if mask is None else mask.to(next(iter(wrapper.pairs()[0].tensors().values())).device)

    def state_dict(self):
        state = {}
        for stem, pair, alpha in self._slots():
            for suffix, tensor in pair.tensors().items():
                state[f"{stem}.{suffix}"] = tensor.detach().to("cpu", LORA_DTYPE, copy=True)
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
                for suffix, tensor in pair.tensors().items():
                    tensor.copy_(state[f"{stem}.{suffix}"])

    def remove(self):
        if self._removed:
            return
        for target, original, _wrapper in self._entries:
            setattr(target.parent, target.name, original)
        self._removed = True

    def to(self, device):
        for _stem, pair, _alpha in self._slots():
            for module in pair.movable():
                module.to(device)
        return self
