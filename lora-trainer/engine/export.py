import os
import re
import uuid
from pathlib import Path

from safetensors import safe_open
from safetensors.torch import save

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
    temporary = path.with_name(f"{path.name}{uuid.uuid4().hex}{TEMPORARY_SUFFIX}")
    try:
        with temporary.open("xb") as handle:
            handle.write(save(tensors, metadata=dict(metadata)))
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def read_lora(path):
    with safe_open(str(path), framework="pt", device="cpu") as handle:
        state = {name: handle.get_tensor(name) for name in handle.keys()}
        metadata = dict(handle.metadata() or {})
    return state, metadata
