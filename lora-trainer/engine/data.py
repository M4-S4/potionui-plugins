import hashlib
import io
import json
import math
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

import torch
from PIL import Image, ImageOps

from .captions import named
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
    face: tuple | None = None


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


def _is_unit(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 1


def _face(entry, name):
    face = entry.get("face")
    if face is None:
        return None
    if not isinstance(face, list) or len(face) != 4 or not all(map(_is_unit, face)) or face[0] >= face[2] or face[1] >= face[3]:
        _fail(name, "the face box must be four numbers from 0 to 1: left, top, right, bottom")
    return tuple(float(value) for value in face)


def bucket_size(width, height, buckets, area=None):
    area = buckets.area if area is None else area
    pixels = width * height * buckets.step**2
    counts = [math.isqrt(side * side * area // pixels) for side in (width, height)]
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
        if any(copies[0].file == name for copies in items):
            _fail(name, "is listed more than once")
        texts = _texts(entry, name)
        face = _face(entry, name)
        path = directory / name
        (width, height), digest = _decode(path, name)
        try:
            sizes = dict.fromkeys(bucket_size(width, height, buckets, area) for area in (buckets.area, *buckets.extra_areas))
        except ValueError as error:
            _fail(name, str(error))
        caption, *variants = (named(text, dataset.trigger, dataset.class_word) for text in texts)
        items.append([Item(index, name, path, caption, width, height, bucket, digest, tuple(variants), face) for bucket in sizes])
    return tuple(copies[rank] for rank in range(len(buckets.extra_areas) + 1) for copies in items if rank < len(copies))


def crop_geometry(image_width, image_height, bucket):
    bucket_width, bucket_height = bucket
    factor = max(bucket_width / image_width, bucket_height / image_height)
    width = max(bucket_width, round(image_width * factor))
    height = max(bucket_height, round(image_height * factor))
    return width, height, (width - bucket_width) // 2, (height - bucket_height) // 2


def load_pixels(item, flip=False):
    bucket_width, bucket_height = item.bucket
    with Image.open(item.path) as source:
        rgba = ImageOps.exif_transpose(source).convert(RGBA)
    image = Image.alpha_composite(Image.new(RGBA, rgba.size, WHITE), rgba).convert(RGB)
    width, height, left, top = crop_geometry(image.width, image.height, item.bucket)
    image = image.resize((width, height), Image.LANCZOS).crop((left, top, left + bucket_width, top + bucket_height))
    if flip:
        image = image.transpose(Image.FLIP_LEFT_RIGHT)
    raw = torch.frombuffer(bytearray(image.tobytes()), dtype=torch.uint8)
    return (raw.reshape(bucket_height, bucket_width, len(RGB)).permute(2, 0, 1).to(torch.float32) / HALF_RANGE - 1.0).contiguous()


def face_weights(item, flip, shape, outside, inside=1.0):
    if item.face is None:
        return None
    bucket_width, bucket_height = item.bucket
    width, height, left, top = crop_geometry(item.width, item.height, item.bucket)
    x0, y0, x1, y1 = item.face
    xs = [min(max(value * width - left, 0), bucket_width) for value in (x0, x1)]
    ys = [min(max(value * height - top, 0), bucket_height) for value in (y0, y1)]
    if flip:
        xs = [bucket_width - xs[1], bucket_width - xs[0]]
    rows, columns = shape
    row_edges = torch.arange(rows + 1, dtype=torch.float64) * bucket_height / rows
    column_edges = torch.arange(columns + 1, dtype=torch.float64) * bucket_width / columns
    inside_rows = (row_edges[1:] > ys[0]) & (row_edges[:-1] < ys[1])
    inside_columns = (column_edges[1:] > xs[0]) & (column_edges[:-1] < xs[1])
    in_the_box = inside_rows[:, None] & inside_columns[None, :]
    return torch.where(in_the_box, float(inside), float(outside)).to(torch.float32)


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
