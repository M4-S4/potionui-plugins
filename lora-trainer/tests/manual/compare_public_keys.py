import argparse
import json
import sys
from pathlib import Path

HEADER_BYTES = 8
METADATA_KEY = "__metadata__"
DOWN, UP, ALPHA = "down", "up", "alpha"
ROLES = {"lora_down.weight": DOWN, "lora_A.weight": DOWN, "lora_up.weight": UP, "lora_B.weight": UP, "alpha": ALPHA}
RANK_DIMENSION = {DOWN: 0, UP: 1}
PREFIXES = ("diffusion_model.", "lora_unet_")
EXIT_SAME, EXIT_DIFFERENT, EXIT_UNREADABLE = 0, 1, 2


def read_header(path):
    path = Path(path)
    not_safetensors = ValueError(f"not a safetensors file: {path.name}")
    with path.open("rb") as handle:
        prefix = handle.read(HEADER_BYTES)
        length = int.from_bytes(prefix, "little")
        if len(prefix) < HEADER_BYTES or length > path.stat().st_size - HEADER_BYTES:
            raise not_safetensors
        raw = handle.read(length)
    try:
        header = json.loads(raw)
        return {name: (entry["dtype"], tuple(entry["shape"])) for name, entry in header.items() if name != METADATA_KEY}
    except (ValueError, TypeError, KeyError, AttributeError):
        raise not_safetensors from None


def identity(name):
    for suffix, role in ROLES.items():
        if name.endswith(f".{suffix}"):
            stem = name[: -len(suffix) - 1]
            stem = next((stem[len(prefix) :] for prefix in PREFIXES if stem.startswith(prefix)), stem)
            return stem.replace(".", "_"), role
    return name, None


def rank_dimension(name):
    return RANK_DIMENSION.get(identity(name)[1])


def without_rank(name, shape):
    dimension = rank_dimension(name)
    return shape if dimension is None else shape[:dimension] + shape[dimension + 1 :]


def ranks(header):
    return sorted({shape[rank_dimension(name)] for name, (_, shape) in header.items() if rank_dimension(name) is not None and len(shape) > rank_dimension(name)})


def modules(names):
    return {stem for stem, role in names if role in RANK_DIMENSION}


def compare(ours, theirs):
    mine, other = {identity(name): name for name in ours}, {identity(name): name for name in theirs}
    pairs = sorted((mine[key], other[key], key[1]) for key in set(mine) & set(other))
    differences = [
        {"name": left, "ours": list(ours[left][1]), "theirs": list(theirs[right][1])}
        for left, right, role in pairs
        if role != ALPHA and without_rank(left, ours[left][1]) != without_rank(right, theirs[right][1])
    ]
    only_ours = sorted(name for key, name in mine.items() if key not in other)
    only_theirs = sorted(name for key, name in other.items() if key not in mine)
    return {
        "only_ours": only_ours,
        "only_theirs": only_theirs,
        "shape_differences": differences,
        "rank_ours": ranks(ours),
        "rank_theirs": ranks(theirs),
        "common": len(pairs),
        "same_modules": modules(mine) == modules(other) and not differences,
        "same_layout": not (only_ours or only_theirs or differences),
    }


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--ours", required=True)
    parser.add_argument("--theirs", required=True)
    args = parser.parse_args(argv)
    try:
        result = compare(read_header(args.ours), read_header(args.theirs))
    except (OSError, ValueError) as error:
        print(f"unreadable file: {error}", file=sys.stderr)
        return EXIT_UNREADABLE
    print(json.dumps(result))
    return EXIT_SAME if result["same_layout"] else EXIT_DIFFERENT


if __name__ == "__main__":
    raise SystemExit(main())
