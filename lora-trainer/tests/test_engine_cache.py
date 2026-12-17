import shutil

import pytest
import torch

from engine import cache
from engine.cache import TensorCache, fingerprint

KEY = "a" * 64
OTHER_KEY = "b" * 64
KNOWN_DIGEST = "1e1ed0ec9cdc8f6ced9509a39bfdac7ccbe65d5b86da64b5e445e9d7c3720f05"


def sample_tensors():
    return {
        "latent": torch.arange(24, dtype=torch.float32).reshape(2, 3, 4),
        "embedding": torch.linspace(-1, 1, 10).to(torch.bfloat16).reshape(2, 5),
        "mask": torch.tensor([True, False, True]),
    }


def names(directory):
    return sorted(entry.name for entry in directory.iterdir())


def test_tensors_keep_their_dtype_shape_and_values_through_a_round_trip(tmp_path):
    store = TensorCache(tmp_path)
    tensors = sample_tensors()
    store.put(KEY, tensors)
    loaded = store.get(KEY)
    assert set(loaded) == set(tensors)
    for name, tensor in tensors.items():
        assert loaded[name].dtype == tensor.dtype
        assert loaded[name].shape == tensor.shape
        assert loaded[name].device.type == "cpu"
        assert torch.equal(loaded[name], tensor)


def test_the_entry_of_a_key_is_a_safetensors_file_named_after_the_key(tmp_path):
    store = TensorCache(tmp_path / "cache")
    assert store.path(KEY) == tmp_path / "cache" / f"{KEY}.safetensors"


def test_put_creates_the_cache_directory_when_it_is_missing(tmp_path):
    store = TensorCache(tmp_path / "deep" / "cache")
    store.put(KEY, sample_tensors())
    assert store.path(KEY).is_file()


def test_a_non_contiguous_view_is_stored_as_plain_values(tmp_path):
    store = TensorCache(tmp_path)
    base = torch.arange(6, dtype=torch.float32).reshape(2, 3)
    store.put(KEY, {"view": base.t()})
    assert torch.equal(store.get(KEY)["view"], base.t())


def test_an_unknown_key_is_a_miss(tmp_path):
    store = TensorCache(tmp_path)
    store.put(KEY, sample_tensors())
    assert store.get(OTHER_KEY) is None


def test_a_miss_in_a_directory_that_does_not_exist_is_none(tmp_path):
    assert TensorCache(tmp_path / "absent").get(KEY) is None


def test_a_truncated_file_is_a_miss_and_a_new_put_repairs_it(tmp_path):
    store = TensorCache(tmp_path)
    store.put(KEY, sample_tensors())
    target = store.path(KEY)
    target.write_bytes(target.read_bytes()[:40])
    assert store.get(KEY) is None
    assert target.is_file()
    store.put(KEY, sample_tensors())
    assert torch.equal(store.get(KEY)["latent"], sample_tensors()["latent"])


def test_a_garbage_file_is_a_miss_and_is_not_deleted(tmp_path):
    store = TensorCache(tmp_path)
    store.path(KEY).write_bytes(b"not a tensor file at all")
    assert store.get(KEY) is None
    assert store.path(KEY).read_bytes() == b"not a tensor file at all"


def test_a_file_copied_under_another_key_is_a_miss(tmp_path):
    store = TensorCache(tmp_path)
    store.put(KEY, sample_tensors())
    shutil.copy(store.path(KEY), store.path(OTHER_KEY))
    assert store.get(OTHER_KEY) is None
    assert store.get(KEY) is not None


def test_a_file_without_metadata_is_a_miss(tmp_path):
    from safetensors.torch import save_file

    store = TensorCache(tmp_path)
    save_file(sample_tensors(), str(store.path(KEY)))
    assert store.get(KEY) is None


def test_put_leaves_only_the_entry_in_the_directory(tmp_path):
    store = TensorCache(tmp_path)
    store.put(KEY, sample_tensors())
    store.put(KEY, sample_tensors())
    assert names(tmp_path) == [f"{KEY}.safetensors"]


def test_a_leftover_temporary_file_is_not_taken_for_an_entry(tmp_path):
    store = TensorCache(tmp_path)
    store.put(OTHER_KEY, sample_tensors())
    leftover = tmp_path / f"{KEY}.interrupted.tmp"
    leftover.write_bytes(store.path(OTHER_KEY).read_bytes())
    assert store.get(KEY) is None


def test_a_failing_write_keeps_the_previous_entry_and_leaves_no_temporary_file(tmp_path, monkeypatch):
    store = TensorCache(tmp_path)
    store.put(KEY, sample_tensors())

    def refuse(tensors, filename, metadata=None):
        with open(filename, "wb") as handle:
            handle.write(b"half")
        raise OSError("disk full")

    monkeypatch.setattr(cache, "save_file", refuse)
    with pytest.raises(OSError, match="disk full"):
        store.put(KEY, {"other": torch.zeros(2)})
    assert names(tmp_path) == [f"{KEY}.safetensors"]
    assert set(store.get(KEY)) == set(sample_tensors())


def test_a_failing_first_write_leaves_the_directory_empty(tmp_path, monkeypatch):
    store = TensorCache(tmp_path)

    def refuse(tensors, filename, metadata=None):
        raise OSError("disk full")

    monkeypatch.setattr(cache, "save_file", refuse)
    with pytest.raises(OSError):
        store.put(KEY, sample_tensors())
    assert names(tmp_path) == []
    assert store.get(KEY) is None


def test_the_fingerprint_is_a_sha256_hex_digest():
    digest = fingerprint("a", 1, 2.5, True)
    assert len(digest) == 64
    assert set(digest) <= set("0123456789abcdef")


def test_equal_parts_give_equal_fingerprints():
    assert fingerprint("a", 1, 2.5, False) == fingerprint("a", 1, 2.5, False)


def test_a_fixed_input_gives_a_fixed_digest():
    assert fingerprint("vae", 1, 0.5, True) == KNOWN_DIGEST


def test_parts_that_concatenate_to_the_same_text_do_not_collide():
    assert fingerprint("ab", "c") != fingerprint("a", "bc")
    assert fingerprint("ab", "") != fingerprint("a", "b")


def test_the_type_of_a_part_counts():
    assert fingerprint(1) != fingerprint("1")
    assert fingerprint(1) != fingerprint(1.0)
    assert fingerprint(True) != fingerprint(1)
    assert fingerprint(True) != fingerprint("true")


def test_the_order_and_the_number_of_parts_count():
    assert fingerprint("a", "b") != fingerprint("b", "a")
    assert fingerprint("a") != fingerprint("a", "a")
    assert fingerprint() != fingerprint("")
