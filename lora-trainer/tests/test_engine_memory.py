import pytest
import torch
from torch import nn

from engine.memory import CheckpointedBlock, compile_blocks, enable_checkpointing, offload_blocks, set_aside

WIDTH = 6
BLOCKS = 3
TOLERANCE = 1e-6
FORMS = 24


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


class SwitchedBlock(QuietBlock):
    mode = "0"

    def forward(self, x, scale=1.0):
        return super().forward(x, scale) if self.mode == "0" else super().forward(x, scale) * len(self.mode)


def test_a_block_seen_in_many_forms_is_compiled_for_each_of_them(fresh_compiler):
    compiled = []

    def counting(graph, inputs):
        compiled.append(graph)
        return graph

    block = make_blocks(SwitchedBlock)[0]
    compile_blocks([block], backend=counting)
    for form in range(FORMS):
        block.mode = "x" * (form + 1)
        block(make_input())
    assert len(compiled) == FORMS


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


class BufferedBlock(QuietBlock):
    def __init__(self, seed):
        super().__init__(seed)
        self.register_buffer("shift", torch.full((WIDTH,), 0.05 * seed))
        self.seen = []

    def forward(self, x, scale=1.0):
        self.seen.append((self.linear.weight.data_ptr(), self.shift.data_ptr(), self.gain.data_ptr()))
        return torch.tanh(self.linear(x) + self.shift) * self.gain * scale + x


def staged(tensor):
    return tensor.clone()


def homes(block):
    return (block.linear.weight.data_ptr(), block.shift.data_ptr())


def test_offloaded_blocks_work_on_staged_frozen_weights_and_go_back_home_after_each_pass():
    blocks = make_blocks(BufferedBlock)
    home = [homes(block) for block in blocks]
    gains = [block.gain.data_ptr() for block in blocks]

    offload_blocks(blocks, 2, torch.device("cpu"), stage=staged)
    with torch.no_grad():
        run(blocks, make_input())

    for index, block in enumerate(blocks):
        weight, shift, gain = block.seen[0]
        assert (weight, shift) != home[index] if index < 2 else (weight, shift) == home[index]
        assert gain == gains[index]
        assert homes(block) == home[index]


def test_offloading_under_checkpointing_gives_the_same_outputs_and_gradients_and_stages_again_for_backward():
    plain = make_blocks(BufferedBlock)
    moved = make_blocks(BufferedBlock)
    home = [homes(block) for block in moved]
    offload_blocks(moved, BLOCKS, torch.device("cpu"), stage=staged)
    enable_checkpointing(moved)
    x = make_input()

    expected, actual = run(plain, x), run(moved, x)
    expected.square().sum().backward()
    actual.square().sum().backward()

    torch.testing.assert_close(actual, expected, atol=TOLERANCE, rtol=0)
    for left, right in zip(gains_of(moved), gains_of(plain)):
        torch.testing.assert_close(left.grad, right.grad, atol=TOLERANCE, rtol=0)
    assert [len(entry.block.seen) for entry in moved] == [2] * BLOCKS
    assert [homes(entry.block) for entry in moved] == home
    assert all(staged_ptr not in home[index] for index, entry in enumerate(moved) for staged_ptr in entry.block.seen[1][:2])


class ScaledBlock(nn.Module):
    def __init__(self):
        super().__init__()
        self.scale = nn.Parameter(torch.linspace(0.5, 1.5, WIDTH, dtype=torch.float64), requires_grad=False)
        self.gain = nn.Parameter(torch.full((WIDTH,), 0.1))

    def forward(self, x):
        return (x + self.gain) * self.scale


def test_a_frozen_weight_kept_for_the_backward_pass_stays_where_it_was_staged():
    blocks = nn.ModuleList(ScaledBlock() for _ in range(BLOCKS))
    kept = [block.scale for block in blocks]
    offload_blocks(blocks, BLOCKS, torch.device("cpu"), stage=lambda home: home.to(torch.float32))
    enable_checkpointing(blocks)

    x = make_input()
    for block in blocks:
        x = block(x)
    x.sum().backward()

    assert x.dtype == torch.float32
    assert all(entry.block.gain.grad.dtype == torch.float32 and entry.block.gain.grad.abs().sum() > 0 for entry in blocks)
    assert all(entry.block.scale is scale and scale.dtype == torch.float64 for entry, scale in zip(blocks, kept))


def test_undo_removes_the_hooks_and_leaves_the_weights_at_home():
    blocks = make_blocks(BufferedBlock)
    home = [homes(block) for block in blocks]

    undo = offload_blocks(blocks, 1, torch.device("cpu"), stage=staged)
    undo()
    with torch.no_grad():
        run(blocks, make_input())

    assert [block.seen[0][:2] for block in blocks] == home


def test_blocks_set_aside_stay_where_they_are_while_the_rest_of_the_model_moves():
    blocks = make_blocks(BufferedBlock)
    originals = list(blocks)

    with set_aside(blocks, 1):
        blocks.to("meta")

    assert list(blocks) == originals
    assert [block.linear.weight.device.type for block in blocks] == ["cpu"] + ["meta"] * (BLOCKS - 1)


def test_blocks_set_aside_come_back_when_the_move_fails():
    blocks = make_blocks(BufferedBlock)
    originals = list(blocks)

    with pytest.raises(RuntimeError), set_aside(blocks, 2):
        raise RuntimeError("the card is full")

    assert list(blocks) == originals


def test_no_block_is_offloaded_for_zero():
    blocks = make_blocks(BufferedBlock)
    home = [homes(block) for block in blocks]

    offload_blocks(blocks, 0, torch.device("cpu"), stage=staged)
    with torch.no_grad():
        run(blocks, make_input())

    assert [block.seen[0][:2] for block in blocks] == home
