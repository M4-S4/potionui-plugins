import hashlib
import json
import os
import shutil
import tempfile
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

from PIL import Image, ImageOps

from src.plugin_api import generate_ulid

from . import dataset_items, datasets, paths
from .errors import Invalid
from .recipes import FACE as FACE_LIKENESS, RECIPES

SCHEMA = 1
CAPTIONS_FILE = "captions.json"
MANIFEST_FILE = "manifest.json"
STAGING_PREFIX = ".staging-"
EXTENSIONS = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}
DECODE_ERRORS = (OSError, SyntaxError, ValueError, Image.DecompressionBombError)
TABLE = datasets.VERSIONS_TABLE
TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S"
FACE = "face"
BOX_DIGITS = 4


def _extension(path):
    try:
        with Image.open(path) as image:
            return EXTENSIONS.get(image.format)
    except DECODE_ERRORS:
        return None


def _copy(user, items, staging):
    from src.plugin_api import media

    unavailable, unsupported, entries = [], [], []
    for number, item in enumerate(items, start=1):
        stem = staging / f"{number:04d}"
        try:
            media.copy_media_file(user, json.loads(item["media_ref"]), stem)
        except (media.MediaRefError, OSError):
            unavailable.append(item["id"])
            continue
        extension = _extension(stem)
        if extension is None:
            unsupported.append(item["id"])
            continue
        path = stem.rename(stem.with_name(stem.name + extension))
        with path.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        entries.append({"file": path.name, "sha256": digest, "bytes": path.stat().st_size, "item": item})
    if unavailable:
        raise Invalid("media_unavailable", "Some images can no longer be read", items=unavailable)
    if unsupported:
        raise Invalid("unsupported_image", "Some images are not PNG, JPEG or WebP", items=unsupported)
    return entries


def _unit(value):
    return round(min(max(value, 0.0), 1.0), BOX_DIGITS)


def _box(face, path):
    with Image.open(path) as image:
        width, height = ImageOps.exif_transpose(image).size
    box = [
        _unit(face["x"] / width), _unit(face["y"] / height),
        _unit((face["x"] + face["width"]) / width), _unit((face["y"] + face["height"]) / height),
    ]
    return box if box[0] < box[2] and box[1] < box[3] else None


def _largest(found):
    return max(found, key=lambda face: face["width"] * face["height"], default=None)


def add_faces(entries, folder, detect):
    images = [folder / entry["file"] for entry in entries]
    for entry, path, faces in zip(entries, images, detect(images)):
        largest = _largest(faces)
        box = None if largest is None else _box(largest, path)
        if box is not None:
            entry[FACE] = box


def _find_faces(entries, staging, recipe):
    from src.plugin_api import media

    try:
        add_faces(entries, staging, partial(media.detect_faces, min_score=recipe.face_min_score))
    except FileNotFoundError:
        return


def _variants(entry, style):
    variants = dataset_items.variants_for(entry["item"], style)
    return [variants] if variants else []


def _face(entry):
    return [{FACE: entry[FACE]}] if FACE in entry else []


def _caption_entry(entry, style):
    variants = dataset_items.variants_for(entry["item"], style)
    return {
        "file": entry["file"], "caption": entry["caption"],
        **({"variants": variants} if variants else {}), **({FACE: entry[FACE]} if FACE in entry else {}),
    }


def _style(style):
    return {} if style == dataset_items.PROSE else {"caption_style": style}


def _fingerprint(dataset, entries, style):
    document = {
        "recipe": dataset["recipe"],
        "trigger_word": dataset["trigger_word"],
        "class_word": dataset["class_word"],
        "items": [[entry["sha256"], entry["caption"], *_variants(entry, style), *_face(entry)] for entry in entries],
        **_style(style),
    }
    return hashlib.sha256(dataset_items.canonical_json(document).encode("utf-8")).hexdigest()


def _existing(dataset_id, fingerprint):
    from src.plugin_api import db

    with db.get_cursor() as cursor:
        cursor.execute(f"SELECT * FROM {TABLE} WHERE dataset_id = ? AND fingerprint = ? ORDER BY id", (dataset_id, fingerprint))
        rows = [dict(row) for row in cursor.fetchall()]
    return next((row for row in rows if paths.version_dir(paths.roots(), dataset_id, row["id"]).is_dir()), None)


def _write_json(path, document):
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False), encoding="utf-8")


def _write_files(staging, dataset, version, entries, style):
    _write_json(staging / CAPTIONS_FILE, {
        "schema": SCHEMA,
        "items": [_caption_entry(entry, style) for entry in entries],
    })
    _write_json(staging / MANIFEST_FILE, {
        "schema": SCHEMA,
        "dataset_id": dataset["id"],
        "version_id": version["id"],
        "recipe": dataset["recipe"],
        "trigger_word": dataset["trigger_word"],
        "class_word": dataset["class_word"],
        "created_at": version["created_at"],
        "fingerprint": version["fingerprint"],
        **_style(style),
        "items": [
            {"file": entry["file"], "sha256": entry["sha256"], "bytes": entry["bytes"], "item_id": entry["item"]["id"]}
            for entry in entries
        ],
    })


def _insert(version):
    from src.plugin_api import db

    with db.get_cursor() as cursor:
        cursor.execute(
            f"INSERT INTO {TABLE} (id, dataset_id, fingerprint, created_at) VALUES (?, ?, ?, ?)",
            (version["id"], version["dataset_id"], version["fingerprint"], version["created_at"]),
        )
        return datasets.fetch(cursor, TABLE, version["id"])


def freeze(user, dataset_id, style=dataset_items.PROSE):
    dataset = datasets.own(user, dataset_id)
    items = [item for item in dataset_items.list_for(user, dataset_id) if item["state"] == dataset_items.ACTIVE]
    if not items:
        raise Invalid("no_active_item", "The dataset has no active item")
    empty = [item["id"] for item in items if not dataset_items.caption_for(item, style)]
    if empty:
        raise Invalid("empty_caption", "Some active items have no caption", items=empty)
    version_id = generate_ulid()
    target = paths.version_dir(paths.roots(), dataset_id, version_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=STAGING_PREFIX, dir=target.parent))
    try:
        entries = [{**entry, "caption": dataset_items.caption_for(entry["item"], style)} for entry in _copy(user, items, staging)]
        if RECIPES[dataset["recipe"]].likeness == FACE_LIKENESS:
            _find_faces(entries, staging, RECIPES[dataset["recipe"]])
        fingerprint = _fingerprint(dataset, entries, style)
        existing = _existing(dataset_id, fingerprint)
        if existing is not None:
            return existing
        created_at = datetime.now(UTC).strftime(TIMESTAMP_FORMAT)
        version = {"id": version_id, "dataset_id": dataset_id, "fingerprint": fingerprint, "created_at": created_at}
        _write_files(staging, dataset, version, entries, style)
        os.replace(staging, target)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    try:
        return _insert(version)
    except BaseException:
        shutil.rmtree(target, ignore_errors=True)
        raise


def find(version_id):
    from src.plugin_api import db

    with db.get_cursor() as cursor:
        return datasets.fetch(cursor, TABLE, version_id)


def get(user, version_id):
    return datasets.child(user, TABLE, version_id, "version")


def list_for(user, dataset_id):
    from src.plugin_api import db

    datasets.get(user, dataset_id)
    with db.get_cursor() as cursor:
        cursor.execute(f"SELECT * FROM {TABLE} WHERE dataset_id = ? ORDER BY id", (dataset_id,))
        return [dict(row) for row in cursor.fetchall()]
