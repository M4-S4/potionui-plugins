import re
from contextlib import contextmanager

from torch import nn
from torch.nn.functional import linear

from .errors import EngineError
from .lora import WEIGHTS_ERROR

KEY = re.compile(r"^diffusion_model\.(.+)\.lora_([AB])\.weight$")
DOWN, UP = "A", "B"
BASE = "base"
DERIVED_CACHES = "release_derived_caches"


def _refuse(message, detail):
    raise EngineError(WEIGHTS_ERROR, f"the training LoRA {message}", detail)


class FrozenLora(nn.Module):
    def __init__(self, base, down, up, strength):
        super().__init__()
        self.base = base
        self.register_buffer("down", down, persistent=False)
        self.register_buffer("up", up, persistent=False)
        self.strength = strength
        self.enabled = True

    def forward(self, x):
        output = self.base(x)
        if not self.enabled:
            return output
        delta = linear(linear(x.to(output.dtype), self.down.to(output.dtype)), self.up.to(output.dtype))
        return output + self.strength * delta


def _grouped(state):
    pairs = {}
    for key, tensor in state.items():
        found = KEY.match(key)
        if found is None:
            _refuse(f"holds the unknown key {key}", {"key": key})
        pairs.setdefault(found[1], {})[found[2]] = tensor
    for path, parts in pairs.items():
        if set(parts) != {DOWN, UP} or parts[DOWN].shape[0] != parts[UP].shape[1]:
            _refuse(f"has no matching pair of weights for {path}", {"path": path})
    return pairs


def _slot(module, path):
    parent, _, name = path.rpartition(".")
    try:
        owner = module.get_submodule(parent)
        found = getattr(owner, name)
    except AttributeError:
        _refuse(f"names {path}, which the model does not have", {"path": path})
    return (found, BASE, found.base) if hasattr(found, BASE) else (owner, name, found)


def _check(path, base, parts):
    given = (parts[DOWN].shape[1], parts[UP].shape[0])
    wanted = (base.in_features, base.out_features)
    if given != wanted:
        _refuse(f"is made for {given[0]} to {given[1]} at {path}, the model has {wanted[0]} to {wanted[1]}", {"path": path})


class TrainingLora:
    def __init__(self, module, wrappers):
        self.module = module
        self.wrappers = wrappers

    def _switch(self, enabled):
        for wrapper in self.wrappers:
            wrapper.enabled = enabled
        getattr(self.module, DERIVED_CACHES, lambda: None)()

    @contextmanager
    def disabled(self):
        self._switch(False)
        try:
            yield
        finally:
            self._switch(True)


def attach(module, state, strength):
    placed = []
    for path, parts in _grouped(state).items():
        owner, name, base = _slot(module, path)
        _check(path, base, parts)
        device = next(base.parameters()).device
        placed.append((owner, name, FrozenLora(base, parts[DOWN].to(device), parts[UP].to(device), strength)))
    for owner, name, wrapper in placed:
        setattr(owner, name, wrapper)
    return TrainingLora(module, [wrapper for _owner, _name, wrapper in placed])
