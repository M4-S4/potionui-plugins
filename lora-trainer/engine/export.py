import os
import re
import tempfile
from pathlib import Path

from safetensors import safe_open
from safetensors.torch import save_file

ABSOLUTE_PATH = re.compile(r"^(?:[/~]|[A-Za-z]:[\\/]|\\\\)")
TEMPORARY_SUFFIX = ".tmp"


def check_metadata(metadata):
    for key, value in metadata.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise TypeError(f"metadata entry {key!r} must have a str key and a str value")
        if ABSOLUTE_PATH.match(value):
            raise ValueError(f"metadata value of {key!r} looks like an absolute path")


def save_lora(path, state, metadata):
    check_metadata(metadata)
    tensors = {name: tensor.detach().cpu().contiguous() for name, tensor in state.items()}
    path = Path(path)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=TEMPORARY_SUFFIX)
    os.close(descriptor)
    try:
        save_file(tensors, temporary, metadata=dict(metadata))
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def read_lora(path):
    with safe_open(str(path), framework="pt", device="cpu") as handle:
        state = {name: handle.get_tensor(name) for name in handle.keys()}
        metadata = dict(handle.metadata() or {})
    return state, metadata
