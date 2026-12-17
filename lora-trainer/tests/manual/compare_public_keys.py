import argparse
import json
import sys
from pathlib import Path

HEADER_BYTES = 8
METADATA_KEY = "__metadata__"
DOWN, UP, ALPHA = "lora_down.weight", "lora_up.weight", "alpha"
RANK_DIMENSION = {DOWN: 0, UP: 1}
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


def rank_dimension(name):
    return next((dimension for suffix, dimension in RANK_DIMENSION.items() if name.endswith(suffix)), None)


def without_rank(name, shape):
    dimension = rank_dimension(name)
    return shape if dimension is None else shape[:dimension] + shape[dimension + 1 :]


def ranks(header):
    return sorted({shape[rank_dimension(name)] for name, (_, shape) in header.items() if rank_dimension(name) is not None and len(shape) > rank_dimension(name)})


def compare(ours, theirs):
    common = sorted(set(ours) & set(theirs))
    differences = [
        {"name": name, "ours": list(ours[name][1]), "theirs": list(theirs[name][1])}
        for name in common
        if not name.endswith(ALPHA) and without_rank(name, ours[name][1]) != without_rank(name, theirs[name][1])
    ]
    only_ours, only_theirs = sorted(set(ours) - set(theirs)), sorted(set(theirs) - set(ours))
    return {
        "only_ours": only_ours,
        "only_theirs": only_theirs,
        "shape_differences": differences,
        "rank_ours": ranks(ours),
        "rank_theirs": ranks(theirs),
        "common": len(common),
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
