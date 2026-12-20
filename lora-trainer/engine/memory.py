import torch
from torch import nn
from torch.utils.checkpoint import checkpoint


class CheckpointedBlock(nn.Module):
    def __init__(self, block):
        super().__init__()
        self.block = block

    def forward(self, *args, **kwargs):
        if torch.is_grad_enabled():
            return checkpoint(self.block, *args, use_reentrant=False, **kwargs)
        return self.block(*args, **kwargs)


def enable_checkpointing(blocks):
    originals = list(blocks)
    for index, block in enumerate(originals):
        blocks[index] = CheckpointedBlock(block)

    def restore():
        for index, block in enumerate(originals):
            blocks[index] = block

    return restore
