import stat

import pytest
import torch

from engine.export import read_lora, save_lora

ABSOLUTE_VALUES = ["/models/base.safetensors", "~/models/base.safetensors", "D:\\models\\base.safetensors", "D:/models/base.safetensors", "\\\\server\\share\\base.safetensors"]
PLAIN_VALUES = ["moss-image-base", "0.95", "a/b", "16"]


def sample_state():
    return {
        "layer.lora_A": torch.arange(12, dtype=torch.float32).reshape(3, 4),
        "layer.lora_B": torch.ones(4, 2, dtype=torch.bfloat16),
        "layer.alpha": torch.tensor(8.0),
        "layer.index": torch.arange(3, dtype=torch.int64),
    }


def test_tensors_and_metadata_survive_a_round_trip(tmp_path):
    path = tmp_path / "lora.safetensors"
    state = sample_state()
    save_lora(path, state, {"base": "moss-image-base", "rank": "16"})
    loaded, metadata = read_lora(path)
    assert set(loaded) == set(state)
    for key, tensor in state.items():
        assert loaded[key].dtype == tensor.dtype
        assert loaded[key].shape == tensor.shape
        assert torch.equal(loaded[key], tensor)
    assert metadata == {"base": "moss-image-base", "rank": "16"}


def test_a_view_that_requires_grad_is_saved_as_plain_values(tmp_path):
    path = tmp_path / "lora.safetensors"
    weight = torch.arange(6, dtype=torch.float32).reshape(2, 3).requires_grad_()
    save_lora(path, {"w": weight.t()}, {})
    loaded, _ = read_lora(path)
    assert torch.equal(loaded["w"], weight.detach().t())


@pytest.mark.parametrize("metadata", [{"rank": 16}, {"rank": None}, {3: "x"}])
def test_a_metadata_entry_that_is_not_a_string_is_refused_by_name(tmp_path, metadata):
    key = next(iter(metadata))
    with pytest.raises(TypeError, match=str(key)):
        save_lora(tmp_path / "lora.safetensors", sample_state(), metadata)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("value", ABSOLUTE_VALUES)
def test_a_metadata_value_that_looks_like_an_absolute_path_is_refused_by_name(tmp_path, value):
    with pytest.raises(ValueError, match="base_model"):
        save_lora(tmp_path / "lora.safetensors", sample_state(), {"base_model": value})
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("value", PLAIN_VALUES)
def test_a_plain_metadata_value_is_accepted(tmp_path, value):
    path = tmp_path / "lora.safetensors"
    save_lora(path, sample_state(), {"key": value})
    assert read_lora(path)[1] == {"key": value}


def test_a_failing_save_leaves_neither_the_file_nor_a_temporary_file(tmp_path):
    with pytest.raises(Exception):
        save_lora(tmp_path / "lora.safetensors", {"w": "not a tensor"}, {})
    assert list(tmp_path.iterdir()) == []


def test_an_existing_file_is_replaced_by_the_new_content(tmp_path):
    path = tmp_path / "lora.safetensors"
    save_lora(path, {"old": torch.zeros(2)}, {"version": "1"})
    save_lora(path, {"new": torch.ones(3)}, {"version": "2"})
    loaded, metadata = read_lora(path)
    assert set(loaded) == {"new"}
    assert metadata == {"version": "2"}
    assert list(tmp_path.iterdir()) == [path]


def test_a_failing_save_keeps_the_existing_file(tmp_path):
    path = tmp_path / "lora.safetensors"
    save_lora(path, {"old": torch.zeros(2)}, {"version": "1"})
    with pytest.raises(ValueError):
        save_lora(path, {"new": torch.ones(3)}, {"version": "/models/x"})
    assert set(read_lora(path)[0]) == {"old"}
    assert list(tmp_path.iterdir()) == [path]


def test_the_saved_file_has_the_permissions_of_any_newly_created_file(tmp_path):
    path = tmp_path / "lora.safetensors"
    ordinary = tmp_path / "ordinary"
    ordinary.write_bytes(b"")
    save_lora(path, sample_state(), {})
    assert stat.S_IMODE(path.stat().st_mode) == stat.S_IMODE(ordinary.stat().st_mode)
