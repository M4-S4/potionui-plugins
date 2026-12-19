import json

import pytest
import torch

import engine.checkpoint as checkpoint
from engine.checkpoint import generator_state, latest_complete, load_checkpoint, restore_generator, write_checkpoint
from engine.errors import EngineError

TRAINER_STATE = {"step": 3, "epoch": 1, "seen": ["a.png", "b.png"], "loss": 0.125, "done": False, "note": None}
LEARNING_RATE = 0.05


def lora_state(seed=0):
    generator = torch.Generator().manual_seed(seed)
    return {
        "down.weight": torch.randn(4, 8, generator=generator, dtype=torch.float32),
        "up.weight": torch.randn(8, 4, generator=generator).to(torch.bfloat16),
        "alpha": torch.tensor(4.0, dtype=torch.float16),
    }


def empty_optimizer_state():
    return torch.optim.AdamW([torch.nn.Parameter(torch.zeros(1))]).state_dict()


def step_directories(run_dir):
    return sorted(path.name for path in (run_dir / "checkpoints").glob("step-*"))


def toy_problem():
    generator = torch.Generator().manual_seed(1)
    inputs = torch.randn(16, 3, generator=generator)
    targets = torch.randn(16, 2, generator=generator)
    start = torch.randn(3, 2, generator=generator)
    return inputs, targets, start


def train(parameter, optimizer, inputs, targets, steps):
    for _ in range(steps):
        optimizer.zero_grad()
        loss = ((inputs @ parameter - targets) ** 2).mean()
        loss.backward()
        optimizer.step()


def test_tensors_come_back_equal_with_their_dtype(tmp_path):
    original = lora_state()
    path = write_checkpoint(tmp_path, 3, original, empty_optimizer_state(), TRAINER_STATE)
    loaded, _, _ = load_checkpoint(path)
    assert set(loaded) == set(original)
    for name, tensor in original.items():
        assert loaded[name].dtype == tensor.dtype
        assert torch.equal(loaded[name], tensor)


def test_the_checkpoint_directory_is_named_after_the_padded_step_and_marked_complete(tmp_path):
    path = write_checkpoint(tmp_path, 42, lora_state(), empty_optimizer_state(), TRAINER_STATE)
    assert path == tmp_path / "checkpoints" / "step-00000042"
    assert sorted(child.name for child in path.iterdir()) == ["complete", "lora.safetensors", "optimizer.pt", "trainer_state.json"]
    assert (path / "complete").read_bytes() == b""


def test_the_trainer_state_comes_back_as_written(tmp_path):
    path = write_checkpoint(tmp_path, 3, lora_state(), empty_optimizer_state(), TRAINER_STATE)
    _, _, loaded = load_checkpoint(path)
    assert loaded == TRAINER_STATE
    assert json.loads((path / "trainer_state.json").read_text(encoding="utf-8")) == TRAINER_STATE


def test_a_resumed_adamw_run_ends_where_an_uninterrupted_run_ends(tmp_path):
    inputs, targets, start = toy_problem()

    straight = torch.nn.Parameter(start.clone())
    straight_optimizer = torch.optim.AdamW([straight], lr=LEARNING_RATE)
    train(straight, straight_optimizer, inputs, targets, 4)

    first = torch.nn.Parameter(start.clone())
    first_optimizer = torch.optim.AdamW([first], lr=LEARNING_RATE)
    train(first, first_optimizer, inputs, targets, 3)
    path = write_checkpoint(tmp_path, 3, {"weight": first.detach().clone()}, first_optimizer.state_dict(), TRAINER_STATE)

    loaded_lora, loaded_optimizer, _ = load_checkpoint(path)
    resumed = torch.nn.Parameter(start.clone())
    with torch.no_grad():
        resumed.copy_(loaded_lora["weight"])
    resumed_optimizer = torch.optim.AdamW([resumed], lr=LEARNING_RATE)
    resumed_optimizer.load_state_dict(loaded_optimizer)
    train(resumed, resumed_optimizer, inputs, targets, 1)

    assert not torch.equal(resumed, first)
    assert torch.equal(resumed, straight)


def test_no_checkpoints_directory_means_no_latest_checkpoint(tmp_path):
    assert latest_complete(tmp_path) is None


def test_a_directory_without_the_complete_marker_is_ignored(tmp_path):
    write_checkpoint(tmp_path, 5, lora_state(), empty_optimizer_state(), TRAINER_STATE)
    (tmp_path / "checkpoints" / "step-00000009").mkdir()
    assert latest_complete(tmp_path) == (5, tmp_path / "checkpoints" / "step-00000005")


def test_the_highest_complete_step_wins_over_lower_ones_and_a_higher_incomplete_one(tmp_path):
    for step in (2, 10, 7):
        write_checkpoint(tmp_path, step, lora_state(step), empty_optimizer_state(), TRAINER_STATE)
    path = write_checkpoint(tmp_path, 20, lora_state(), empty_optimizer_state(), TRAINER_STATE)
    (path / "complete").unlink()
    assert latest_complete(tmp_path) == (10, tmp_path / "checkpoints" / "step-00000010")


def test_loading_a_directory_without_the_complete_marker_is_an_internal_error(tmp_path):
    path = write_checkpoint(tmp_path, 1, lora_state(), empty_optimizer_state(), TRAINER_STATE)
    (path / "complete").unlink()
    with pytest.raises(EngineError) as raised:
        load_checkpoint(path)
    assert raised.value.error_class == "internal"
    assert "complete" in raised.value.message


def test_a_failure_during_the_write_leaves_no_step_directory_and_the_next_write_cleans_up(tmp_path, monkeypatch):
    write_checkpoint(tmp_path, 1, lora_state(), empty_optimizer_state(), TRAINER_STATE)
    real_save = torch.save

    def broken_save(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(checkpoint.torch, "save", broken_save)
    with pytest.raises(OSError, match="disk full"):
        write_checkpoint(tmp_path, 2, lora_state(), empty_optimizer_state(), TRAINER_STATE)
    assert step_directories(tmp_path) == ["step-00000001"]
    assert latest_complete(tmp_path) == (1, tmp_path / "checkpoints" / "step-00000001")
    leftovers = [path for path in (tmp_path / "checkpoints").iterdir() if not path.name.startswith("step-")]
    assert leftovers

    monkeypatch.setattr(checkpoint.torch, "save", real_save)
    write_checkpoint(tmp_path, 3, lora_state(), empty_optimizer_state(), TRAINER_STATE)
    assert sorted(path.name for path in (tmp_path / "checkpoints").iterdir()) == ["step-00000001", "step-00000003"]


def test_writing_the_same_step_twice_keeps_the_second_content(tmp_path):
    write_checkpoint(tmp_path, 4, lora_state(0), empty_optimizer_state(), {"version": 1})
    path = write_checkpoint(tmp_path, 4, lora_state(1), empty_optimizer_state(), {"version": 2})
    loaded_lora, _, loaded_trainer = load_checkpoint(path)
    assert loaded_trainer == {"version": 2}
    assert torch.equal(loaded_lora["down.weight"], lora_state(1)["down.weight"])
    assert sorted(path.name for path in (tmp_path / "checkpoints").iterdir()) == ["step-00000004"]


def test_a_restored_generator_draws_what_an_uninterrupted_generator_draws(tmp_path):
    straight = torch.Generator().manual_seed(123)
    torch.rand(5, generator=straight)
    saved = generator_state(straight)
    expected = torch.rand(10, generator=straight)

    path = write_checkpoint(tmp_path, 1, lora_state(), empty_optimizer_state(), {"noise": saved})
    _, _, trainer_state = load_checkpoint(path)
    restored = torch.Generator().manual_seed(999)
    restore_generator(restored, trainer_state["noise"])
    assert isinstance(saved, str)
    assert torch.equal(torch.rand(10, generator=restored), expected)


def saved_steps(run_dir, steps):
    return [write_checkpoint(run_dir, step, lora_state(step), empty_optimizer_state(), TRAINER_STATE) for step in steps]


def test_merging_checkpoints_writes_the_equal_mean_of_their_weights_in_their_dtypes_with_the_steps_it_came_from(tmp_path):
    folders = saved_steps(tmp_path, (300, 600, 900))

    merged = checkpoint.merge_checkpoints(tmp_path, folders)

    state = checkpoint.load_file(merged / checkpoint.LORA_FILE)
    states = [lora_state(step) for step in (300, 600, 900)]
    expected_down = sum(each["down.weight"] for each in states) / 3
    expected_up = (sum(each["up.weight"].float() for each in states) / 3).to(torch.bfloat16)
    assert torch.allclose(state["down.weight"], expected_down)
    assert state["up.weight"].dtype == torch.bfloat16
    assert torch.equal(state["up.weight"], expected_up)
    assert state["alpha"].dtype == torch.float16 and state["alpha"].item() == 4.0
    assert checkpoint.merged_steps(merged) == [300, 600, 900]
    assert (merged / checkpoint.COMPLETE_FILE).is_file()
    assert not (merged / checkpoint.OPTIMIZER_FILE).exists()


def merged_name(*steps):
    return checkpoint.MERGED_PREFIX + "-".join(checkpoint.step_name(step) for step in steps)


def test_a_merged_checkpoint_is_named_after_its_steps_and_is_never_taken_for_a_step_to_resume_from(tmp_path):
    folders = saved_steps(tmp_path, (900, 300, 600))

    merged = checkpoint.merge_checkpoints(tmp_path, folders)

    assert merged.name == merged_name(300, 600, 900)
    assert checkpoint.merged_steps(merged) == [300, 600, 900]
    assert latest_complete(tmp_path) == (900, tmp_path / "checkpoints" / checkpoint.step_name(900))
    assert step_directories(tmp_path) == [checkpoint.step_name(step) for step in (300, 600, 900)]


def test_merging_again_replaces_the_merged_checkpoint_and_leaves_no_staging_folder(tmp_path):
    folders = saved_steps(tmp_path, (300, 600))
    checkpoint.merge_checkpoints(tmp_path, folders)

    merged = checkpoint.merge_checkpoints(tmp_path, folders)

    assert sorted(path.name for path in (tmp_path / "checkpoints").iterdir()) == [
        merged.name,
        checkpoint.step_name(300),
        checkpoint.step_name(600),
    ]


def test_two_merges_that_end_on_the_same_step_are_both_kept(tmp_path):
    first, second, third = saved_steps(tmp_path, (300, 600, 900))

    wide = checkpoint.merge_checkpoints(tmp_path, [first, second, third])
    narrow = checkpoint.merge_checkpoints(tmp_path, [second, third])

    assert (wide.name, narrow.name) == (merged_name(300, 600, 900), merged_name(600, 900))
    assert (checkpoint.merged_steps(wide), checkpoint.merged_steps(narrow)) == ([300, 600, 900], [600, 900])


def test_a_step_checkpoint_has_no_merged_steps(tmp_path):
    assert checkpoint.merged_steps(saved_steps(tmp_path, (300,))[0]) is None


@pytest.mark.parametrize(
    "change",
    [
        lambda state: state.update(alpha=torch.tensor(8.0, dtype=torch.float16)),
        lambda state: state.pop("up.weight"),
        lambda state: state.update(extra=torch.zeros(1)),
        lambda state: state.update({"down.weight": torch.zeros(2, 8)}),
    ],
)
def test_checkpoints_of_different_shapes_or_ranks_are_refused_and_nothing_is_written(tmp_path, change):
    first, second = saved_steps(tmp_path, (300, 600))
    state = lora_state(600)
    change(state)
    checkpoint.save_file({name: tensor.contiguous() for name, tensor in state.items()}, second / checkpoint.LORA_FILE)

    with pytest.raises(EngineError) as raised:
        checkpoint.merge_checkpoints(tmp_path, [first, second])

    assert raised.value.error_class == "internal"
    assert step_directories(tmp_path) == [checkpoint.step_name(300), checkpoint.step_name(600)]
    assert sorted(path.name for path in (tmp_path / "checkpoints").iterdir()) == step_directories(tmp_path)
