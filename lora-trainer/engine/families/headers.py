import json
import os
import re
import struct
from pathlib import Path

from ..errors import EngineError

HEADER_SIZE_BYTES = 8
METADATA_KEY = "__metadata__"
NOT_SAFETENSORS = "is not a safetensors file"
MATRIX_DIMENSIONS = 2


def read_header(path, refuse):
    name = Path(path).name
    try:
        with open(path, "rb") as handle:
            size = os.fstat(handle.fileno()).st_size
            prefix = handle.read(HEADER_SIZE_BYTES)
            if len(prefix) < HEADER_SIZE_BYTES:
                raise refuse(name, NOT_SAFETENSORS)
            (length,) = struct.unpack("<Q", prefix)
            if length > size - HEADER_SIZE_BYTES:
                raise refuse(name, NOT_SAFETENSORS)
            raw = handle.read(length)
    except OSError as error:
        raise refuse(name, f"cannot be read ({error.strerror or type(error).__name__})") from error
    try:
        header = json.loads(raw)
    except ValueError as error:
        raise refuse(name, NOT_SAFETENSORS) from error
    if not isinstance(header, dict):
        raise refuse(name, NOT_SAFETENSORS)
    tensors = {key: entry for key, entry in header.items() if key != METADATA_KEY}
    ends = []
    for entry in tensors.values():
        offsets = entry.get("data_offsets") if isinstance(entry, dict) else None
        if not isinstance(offsets, list) or len(offsets) != 2 or not isinstance(entry.get("dtype"), str):
            raise refuse(name, NOT_SAFETENSORS)
        ends.append(offsets[1])
    if HEADER_SIZE_BYTES + length + max(ends, default=0) > size:
        raise refuse(name, "is incomplete: its header announces more data than the file holds")
    return tensors


def strip_prefix(tensors, prefixes, exclusive=None):
    keys = list(tensors)
    if exclusive and keys and all(key.startswith(exclusive) for key in keys):
        prefix = exclusive
    else:
        counts = {candidate: sum(key.startswith(candidate) for key in keys) for candidate in prefixes}
        best = max(counts, key=counts.get)
        prefix = best if counts[best] else ""
    return {key[len(prefix):]: entry for key, entry in tensors.items() if key.startswith(prefix)}


def count_blocks(name, tensors, blocks, label, refuse):
    prefix = f"{blocks}."
    indices = {int(index) for key in tensors if key.startswith(prefix) and (index := key[len(prefix):].split(".", 1)[0]).isdigit()}
    if not indices:
        raise refuse(name, f"has no {label}")
    missing = sorted(set(range(max(indices) + 1)) - indices)
    if missing:
        raise refuse(name, f"misses {label} {missing[0]} of its {max(indices) + 1}")
    return max(indices) + 1


def weight(name, tensors, key, refuse):
    entry = tensors.get(f"{key}.weight")
    if entry is None:
        raise refuse(name, f"misses the weight of {key}")
    return entry


def matrix(name, tensors, key, refuse):
    entry = weight(name, tensors, key, refuse)
    shape = entry.get("shape")
    if not isinstance(shape, list) or len(shape) != MATRIX_DIMENSIONS or not all(type(size) is int and size > 0 for size in shape):
        raise refuse(name, f"stores {key} with the shape {shape}, not a matrix")
    return entry["dtype"], (shape[1], shape[0])


def _unreadable(name, reason):
    return EngineError("weights", f"{name} {reason}", {"file": name})


def block_bytes(path, lists):
    found = {}
    for key, entry in read_header(path, _unreadable).items():
        start, end = entry["data_offsets"]
        for place, blocks in enumerate(lists):
            match = re.match(rf"(|.*\.){re.escape(blocks)}\.(\d+)\.", key)
            if match:
                sizes = found.setdefault(place, {}).setdefault(match[1], {})
                sizes[int(match[2])] = sizes.get(int(match[2]), 0) + end - start
                break
    largest = [max(found[place].values(), key=lambda sizes: sum(sizes.values())) for place in sorted(found)]
    return [sizes[index] for sizes in largest for index in sorted(sizes)]
