import hashlib
import io
import json
import math
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

import torch
from PIL import Image, ImageOps

from .errors import EngineError

CAPTIONS_FILE = "captions.json"
SCHEMA = 1
RGB = "RGB"
RGBA = "RGBA"
WHITE = (255, 255, 255, 255)
HALF_RANGE = 127.5
DECODE_ERRORS = (OSError, SyntaxError, ValueError, Image.DecompressionBombError)
NOT_A_FILE_NAMES = ("", ".", "..")


@dataclass(frozen=True)
class Item:
    index: int
    file: str
    path: Path
    caption: str
    width: int
    height: int
    bucket: tuple
    sha256: str
    variants: tuple = ()


def _fail(file, reason):
    raise EngineError("data", f"{file}: {reason}", {"file": file})


def _is_plain_name(name):
    return name not in NOT_A_FILE_NAMES and PurePosixPath(name).name == name == PureWindowsPath(name).name


def _is_entry(entry):
    return isinstance(entry, dict) and isinstance(entry.get("file"), str) and "caption" in entry


def _read_entries(directory):
    try:
        document = json.loads((directory / CAPTIONS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        _fail(CAPTIONS_FILE, f"cannot be read as JSON ({error})")
    if not isinstance(document, dict) or type(document.get("schema")) is not int:
        _fail(CAPTIONS_FILE, "must be an object with an integer schema and a list of items")
    if document["schema"] != SCHEMA:
        _fail(CAPTIONS_FILE, f"schema {document['schema']} is not supported, expected {SCHEMA}")
    entries = document.get("items")
    if not isinstance(entries, list) or not entries:
        _fail(CAPTIONS_FILE, "items must be a non-empty list")
    if not all(map(_is_entry, entries)):
        _fail(CAPTIONS_FILE, "every item must be an object with a file name and a caption")
    return entries


def _decode(path, name):
    if not path.is_file():
        _fail(name, "the image file does not exist")
    content = path.read_bytes()
    try:
        with Image.open(io.BytesIO(content)) as image:
            image.load()
            size = ImageOps.exif_transpose(image).size
    except DECODE_ERRORS as error:
        _fail(name, f"the image cannot be decoded ({error})")
    return size, hashlib.sha256(content).hexdigest()


def _is_text(value):
    return isinstance(value, str) and bool(value.strip())


def _texts(entry, name):
    variants = entry.get("variants", [])
    if not isinstance(variants, list) or not all(map(_is_text, variants)):
        _fail(name, "the variants must be a list of non-empty strings")
    if not _is_text(entry["caption"]):
        _fail(name, "the caption must be a non-empty string")
    return [text.strip() for text in [entry["caption"], *variants]]


def bucket_size(width, height, buckets):
    pixels = width * height * buckets.step**2
    counts = [math.isqrt(side * side * buckets.area // pixels) for side in (width, height)]
    if not buckets.upscale:
        counts = [min(count, side // buckets.step) for count, side in zip(counts, (width, height))]
    size = tuple(count * buckets.step for count in counts)
    if min(size) < buckets.step:
        raise ValueError(f"a {width}x{height} image is too small to fill a bucket of step {buckets.step}")
    return size


def read_dataset(dataset, buckets):
    directory = Path(dataset.version_dir)
    if not directory.is_dir():
        _fail(directory.name, "the dataset directory does not exist")
    items = []
    for index, entry in enumerate(_read_entries(directory)):
        name = entry["file"]
        if not _is_plain_name(name):
            _fail(name, "must be a plain file name")
        if any(item.file == name for item in items):
            _fail(name, "is listed more than once")
        texts = _texts(entry, name)
        path = directory / name
        (width, height), digest = _decode(path, name)
        try:
            bucket = bucket_size(width, height, buckets)
        except ValueError as error:
            _fail(name, str(error))
        caption, *variants = (f"{dataset.trigger} {dataset.class_word}, {text}" for text in texts)
        items.append(Item(index, name, path, caption, width, height, bucket, digest, tuple(variants)))
    return tuple(items)


def load_pixels(item, flip=False):
    bucket_width, bucket_height = item.bucket
    with Image.open(item.path) as source:
        rgba = ImageOps.exif_transpose(source).convert(RGBA)
    image = Image.alpha_composite(Image.new(RGBA, rgba.size, WHITE), rgba).convert(RGB)
    factor = max(bucket_width / image.width, bucket_height / image.height)
    width = max(bucket_width, round(image.width * factor))
    height = max(bucket_height, round(image.height * factor))
    left = (width - bucket_width) // 2
    top = (height - bucket_height) // 2
    image = image.resize((width, height), Image.LANCZOS).crop((left, top, left + bucket_width, top + bucket_height))
    if flip:
        image = image.transpose(Image.FLIP_LEFT_RIGHT)
    raw = torch.frombuffer(bytearray(image.tobytes()), dtype=torch.uint8)
    return (raw.reshape(bucket_height, bucket_width, len(RGB)).permute(2, 0, 1).to(torch.float32) / HALF_RANGE - 1.0).contiguous()


def epoch_batches(items, batch_size, generator):
    groups = {}
    for position, item in enumerate(items):
        groups.setdefault(item.bucket, []).append(position)
    batches = []
    for bucket in sorted(groups):
        members = groups[bucket]
        order = torch.randperm(len(members), generator=generator).tolist()
        shuffled = [members[place] for place in order]
        batches.extend(tuple(shuffled[start : start + batch_size]) for start in range(0, len(shuffled), batch_size))
    return tuple(batches[place] for place in torch.randperm(len(batches), generator=generator).tolist())
