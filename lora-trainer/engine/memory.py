from contextlib import contextmanager

import torch
from torch import nn
from torch.utils.checkpoint import checkpoint, set_checkpoint_early_stop

FORWARD = "forward"
OFFLOADED = "lora_trainer_offloaded"
COMPILED_FORMS = 64


class CheckpointedBlock(nn.Module):
    def __init__(self, block):
        super().__init__()
        self.block = block

    def forward(self, *args, **kwargs):
        if not torch.is_grad_enabled():
            return self.block(*args, **kwargs)
        if not getattr(self.block, OFFLOADED, False):
            return checkpoint(self.block, *args, use_reentrant=False, **kwargs)
        with set_checkpoint_early_stop(False):
            return checkpoint(self.block, *args, use_reentrant=False, **kwargs)


def enable_checkpointing(blocks, unchecked=0):
    originals = list(blocks)
    for index, block in enumerate(originals[: max(0, len(originals) - unchecked)]):
        blocks[index] = CheckpointedBlock(block)

    def restore():
        for index, block in enumerate(originals):
            blocks[index] = block

    return restore


def compile_blocks(blocks, backend="inductor"):
    compiled = list(blocks)
    for block in compiled:
        block.forward = torch.compile(block.forward, backend=backend, recompile_limit=COMPILED_FORMS)

    def undo():
        for block in compiled:
            block.__dict__.pop(FORWARD, None)

    return undo


def _frozen(block):
    for owner in block.modules():
        for held in (owner._parameters, owner._buffers):
            yield from ((held, name, tensor) for name, tensor in held.items() if tensor is not None and not tensor.requires_grad)


def _staged(tensor, data):
    return nn.Parameter(data, requires_grad=False) if isinstance(tensor, nn.Parameter) else data


@contextmanager
def set_aside(blocks, count):
    waiting = list(blocks)[:count]
    for index in range(len(waiting)):
        blocks[index] = nn.Identity()
    try:
        yield
    finally:
        for index, block in enumerate(waiting):
            blocks[index] = block


def _pinned(home):
    try:
        return home.pin_memory()
    except RuntimeError:
        return home


def offload_blocks(blocks, count, device, stage=None):
    pin = device.type == "cuda"
    stage = stage or (lambda home: home.to(device, non_blocking=True))
    handles, offloaded = [], []
    for block in list(blocks)[:count]:
        entries = []
        for held, name, tensor in _frozen(block):
            home = tensor.data.to("cpu")
            tensor.data = _pinned(home) if pin else home
            entries.append((held, name, tensor))

        def load(_module, _inputs, entries=entries):
            for held, name, tensor in entries:
                held[name] = _staged(tensor, stage(tensor.data))

        def unload(_module, _inputs, _output, entries=entries):
            for held, name, tensor in entries:
                held[name] = tensor

        handles += [block.register_forward_pre_hook(load), block.register_forward_hook(unload)]
        setattr(block, OFFLOADED, True)
        offloaded.append(block)

    def undo():
        for handle in handles:
            handle.remove()
        for block in offloaded:
            delattr(block, OFFLOADED)

    return undo
