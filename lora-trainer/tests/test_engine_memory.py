import pytest
import torch
from torch import nn

from engine.memory import CheckpointedBlock, compile_blocks, enable_checkpointing

WIDTH = 6
BLOCKS = 3
TOLERANCE = 1e-6


class ToyBlock(nn.Module):
    def __init__(self, seed):
        super().__init__()
        generator = torch.Generator().manual_seed(seed)
        self.linear = nn.Linear(WIDTH, WIDTH)
        self.linear.weight.data = torch.randn(WIDTH, WIDTH, generator=generator)
        self.linear.bias.data = torch.randn(WIDTH, generator=generator)
        self.linear.requires_grad_(False)
        self.gain = nn.Parameter(torch.full((WIDTH,), 0.1) + 0.01 * seed)
        self.calls = 0

    def forward(self, x, scale=1.0):
        self.calls += 1
        return torch.tanh(self.linear(x)) * self.gain * scale + x


class QuietBlock(ToyBlock):
    def forward(self, x, scale=1.0):
        return torch.tanh(self.linear(x)) * self.gain * scale + x


def make_blocks(kind=ToyBlock):
    return nn.ModuleList([kind(seed) for seed in range(BLOCKS)])


def run(blocks, x):
    for block in blocks:
        x = block(x, scale=1.5)
    return x


def make_input():
    return torch.randn(4, WIDTH, generator=torch.Generator().manual_seed(11))


@pytest.fixture
def fresh_compiler():
    torch._dynamo.reset()
    yield
    torch._dynamo.reset()


def failing_backend(graph, inputs):
    raise RuntimeError("this backend cannot compile")


def gains_of(blocks):
    return [entry.block.gain if isinstance(entry, CheckpointedBlock) else entry.gain for entry in blocks]


def test_outputs_and_gradients_are_the_same_with_and_without_checkpointing():
    plain = make_blocks()
    wrapped = make_blocks()
    enable_checkpointing(wrapped)
    x = make_input()
    expected = run(plain, x)
    actual = run(wrapped, x)
    torch.testing.assert_close(actual, expected, atol=TOLERANCE, rtol=0)
    expected.square().sum().backward()
    actual.square().sum().backward()
    for left, right in zip(gains_of(wrapped), gains_of(plain)):
        assert left.grad is not None
        torch.testing.assert_close(left.grad, right.grad, atol=TOLERANCE, rtol=0)


def test_the_wrapped_blocks_give_the_same_output_under_no_grad():
    plain = make_blocks()
    wrapped = make_blocks()
    enable_checkpointing(wrapped)
    x = make_input()
    with torch.no_grad():
        expected = run(plain, x)
        actual = run(wrapped, x)
    torch.testing.assert_close(actual, expected, atol=TOLERANCE, rtol=0)
    assert not actual.requires_grad
    assert [entry.block.calls for entry in wrapped] == [1] * BLOCKS


def test_a_checkpointed_block_runs_again_during_backward_and_a_plain_block_does_not():
    plain = make_blocks()
    wrapped = make_blocks()
    enable_checkpointing(wrapped)
    x = make_input()
    for blocks in (plain, wrapped):
        run(blocks, x).sum().backward()
    assert [block.calls for block in plain] == [1] * BLOCKS
    assert [entry.block.calls for entry in wrapped] == [2] * BLOCKS


def test_restore_puts_back_the_same_objects_and_can_be_called_twice():
    blocks = make_blocks()
    originals = list(blocks)
    restore = enable_checkpointing(blocks)
    assert all(isinstance(entry, CheckpointedBlock) for entry in blocks)
    assert [entry.block for entry in blocks] == originals
    restore()
    restore()
    assert all(left is right for left, right in zip(blocks, originals))
    assert len(blocks) == BLOCKS


def test_the_unchecked_last_blocks_stay_plain_and_give_the_same_gradients():
    plain = make_blocks()
    wrapped = make_blocks()
    enable_checkpointing(wrapped, unchecked=1)
    assert [isinstance(entry, CheckpointedBlock) for entry in wrapped] == [True] * (BLOCKS - 1) + [False]
    x = make_input()
    expected = run(plain, x)
    actual = run(wrapped, x)
    torch.testing.assert_close(actual, expected, atol=TOLERANCE, rtol=0)
    expected.square().sum().backward()
    actual.square().sum().backward()
    for left, right in zip(gains_of(wrapped), gains_of(plain)):
        torch.testing.assert_close(left.grad, right.grad, atol=TOLERANCE, rtol=0)
    assert [block.calls for block in originals_of(wrapped)] == [2] * (BLOCKS - 1) + [1]


def test_unchecking_as_many_blocks_as_there_are_wraps_none():
    blocks = make_blocks()
    originals = list(blocks)
    enable_checkpointing(blocks, unchecked=BLOCKS)
    assert all(left is right for left, right in zip(blocks, originals))


def originals_of(blocks):
    return [entry.block if isinstance(entry, CheckpointedBlock) else entry for entry in blocks]


def test_compiled_checkpointed_blocks_give_the_same_outputs_and_gradients(fresh_compiler):
    plain = make_blocks(QuietBlock)
    compiled = make_blocks(QuietBlock)
    enable_checkpointing(compiled)
    compile_blocks(compiled, backend="aot_eager")
    x = make_input()
    expected = run(plain, x)
    actual = run(compiled, x)
    torch.testing.assert_close(actual, expected, atol=TOLERANCE, rtol=0)
    expected.square().sum().backward()
    actual.square().sum().backward()
    for left, right in zip(gains_of(compiled), gains_of(plain)):
        assert left.grad is not None
        torch.testing.assert_close(left.grad, right.grad, atol=TOLERANCE, rtol=0)


def test_compiling_keeps_the_parameter_names_of_each_block(fresh_compiler):
    blocks = make_blocks()
    names = [sorted(block.state_dict()) for block in blocks]
    compile_blocks(blocks, backend="eager")
    assert [sorted(block.state_dict()) for block in blocks] == names
    assert all(isinstance(block, ToyBlock) for block in blocks)


def test_a_failing_compiler_raises_at_the_first_call_and_undo_brings_back_the_plain_blocks(fresh_compiler):
    plain = make_blocks(QuietBlock)
    blocks = make_blocks(QuietBlock)
    enable_checkpointing(blocks)
    undo = compile_blocks(blocks, backend=failing_backend)
    x = make_input()
    with pytest.raises(Exception, match="this backend cannot compile"):
        run(blocks, x)
    undo()
    undo()
    expected = run(plain, x)
    actual = run(blocks, x)
    torch.testing.assert_close(actual, expected, atol=TOLERANCE, rtol=0)
    expected.square().sum().backward()
    actual.square().sum().backward()
    for left, right in zip(gains_of(blocks), gains_of(plain)):
        torch.testing.assert_close(left.grad, right.grad, atol=TOLERANCE, rtol=0)
