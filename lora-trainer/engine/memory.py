import torch
from torch import nn
from torch.utils.checkpoint import checkpoint

FORWARD = "forward"


class CheckpointedBlock(nn.Module):
    def __init__(self, block):
        super().__init__()
        self.block = block

    def forward(self, *args, **kwargs):
        if torch.is_grad_enabled():
            return checkpoint(self.block, *args, use_reentrant=False, **kwargs)
        return self.block(*args, **kwargs)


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
        block.forward = torch.compile(block.forward, backend=backend)

    def undo():
        for block in compiled:
            block.__dict__.pop(FORWARD, None)

    return undo
