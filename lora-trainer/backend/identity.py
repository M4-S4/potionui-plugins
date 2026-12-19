import json
import math
from types import SimpleNamespace

from . import dataset_versions, monitor, run_config, runs


def _engine():
    if __name__.count(".") >= 2:
        from ..engine import checkpoint, loop
    else:
        from engine import checkpoint, loop
    return SimpleNamespace(checkpoint=checkpoint, loop=loop)


def samples_folder(run_id):
    return monitor.folder(run_id) / _engine().loop.SAMPLES_DIR


def _unit(vector):
    norm = math.sqrt(sum(value * value for value in vector))
    return None if norm == 0 else [value / norm for value in vector]


def _largest(found):
    return max(found, key=lambda face: face["width"] * face["height"], default=None)


def _vectors(images, detect_faces, embed_faces):
    if not images:
        return []
    largest = [_largest(found) for found in detect_faces(images)]
    shown = [(image, face["landmarks"]) for image, face in zip(images, largest) if face is not None]
    vectors = iter(embed_faces(shown) if shown else [])
    return [None if face is None else next(vectors) for face in largest]


def _reference(run, detect_faces, embed_faces):
    folder = run_config.version_folder(run["dataset_version_id"])
    manifest = json.loads((folder / dataset_versions.MANIFEST_FILE).read_text(encoding="utf-8"))
    images = [folder / item["file"] for item in manifest["items"]]
    found = [vector for vector in _vectors(images, detect_faces, embed_faces) if vector]
    if not found:
        return None
    return _unit([sum(column) / len(found) for column in zip(*found)])


def stem(row):
    folder = row["path"].rsplit("/", 1)[-1]
    return folder if folder.startswith(_engine().checkpoint.MERGED_PREFIX) else _engine().checkpoint.step_name(row["step"])


def samples(run, row):
    engine = _engine()
    prefix = f"{stem(row)}-"
    suffix = engine.loop.PNG_SUFFIX
    seeds = run["config"]["samples"]["seeds"]
    listed = []
    for path in samples_folder(run["id"]).glob(f"{prefix}*{suffix}"):
        index = path.name[len(prefix):-len(suffix)]
        if index.isascii() and index.isdigit() and int(index) < len(seeds):
            listed.append({"path": f"{engine.loop.SAMPLES_DIR}/{path.name}", "prompt_index": int(index), "seed": seeds[int(index)]})
    return sorted(listed, key=lambda sample: sample["prompt_index"])


def _similarity(vectors, reference):
    units = [unit for unit in map(_unit, vectors) if unit is not None]
    if not units:
        return None
    return sum(sum(left * right for left, right in zip(unit, reference)) for unit in units) / len(units)


def score(run_id, detect_faces, embed_faces):
    run = runs.find(run_id)
    pending = [row for row in runs.checkpoints_of(run_id) if row["samples"] is None]
    if not pending:
        return runs.checkpoints_of(run_id)
    reference = _reference(run, detect_faces, embed_faces)
    listed = {row["id"]: samples(run, row) for row in pending}
    files = [sample["path"] for row in pending for sample in listed[row["id"]]] if reference is not None else []
    folder = monitor.folder(run_id)
    found = dict(zip(files, _vectors([folder / path for path in files], detect_faces, embed_faces)))
    for row in pending:
        vectors = [found[sample["path"]] for sample in listed[row["id"]] if found.get(sample["path"])]
        runs.score_checkpoint(row["id"], listed[row["id"]], _similarity(vectors, reference))
    return runs.checkpoints_of(run_id)
