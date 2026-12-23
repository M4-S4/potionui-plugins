import json
import math
import statistics
from types import SimpleNamespace

from . import dataset_versions, monitor, run_config, runs
from .recipes import FACE, RECIPES

SCORE = "score"
PRIOR_SPREAD = 0.044
MEASURED_SPREAD_FROM = 5
CONFIDENCE = 1.96
FACE_MODELS = ("face_detector", "face_embedder")
IMAGE_MODELS = ("image_embedder",)


def _engine():
    if __name__.count(".") >= 2:
        from ..engine import checkpoint, run_files
    else:
        from engine import checkpoint, run_files
    return SimpleNamespace(checkpoint=checkpoint, run_files=run_files)


def samples_folder(run_id):
    return monitor.folder(run_id) / _engine().run_files.SAMPLES_DIR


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


def face_vectors(detect_faces, embed_faces):
    return lambda images: _vectors(images, detect_faces, embed_faces)


def image_vectors(embed_images):
    return lambda images: list(embed_images(images)) if images else []


def _manifest(run):
    folder = run_config.version_folder(run["dataset_version_id"])
    return folder, json.loads((folder / dataset_versions.MANIFEST_FILE).read_text(encoding="utf-8"))


def recipe_of(run):
    return RECIPES[_manifest(run)[1]["recipe"]]


def _reference(run, vectors):
    folder, manifest = _manifest(run)
    images = [folder / item["file"] for item in manifest["items"]]
    found = [vector for vector in vectors(images) if vector]
    if not found:
        return None
    return _unit([sum(column) / len(found) for column in zip(*found)])


def scorer(run, media):
    if recipe_of(run).likeness == FACE:
        return FACE_MODELS, face_vectors(media.detect_faces, media.embed_faces)
    return IMAGE_MODELS, image_vectors(media.embed_images)


def stem(row):
    folder = row["path"].rsplit("/", 1)[-1]
    return folder if folder.startswith(_engine().checkpoint.MERGED_PREFIX) else _engine().checkpoint.step_name(row["step"])


def samples(run, row):
    files = _engine().run_files
    name = stem(row)
    seeds = run["config"]["samples"]["seeds"]
    labels = sorted(
        label for label in (files.sample_label(path.name, name) for path in samples_folder(run["id"]).glob(f"{name}-*{files.PNG_SUFFIX}"))
        if label is not None
    )
    return [
        {
            "path": f"{files.SAMPLES_DIR}/{files.sample_name(name, label)}",
            "prompt_index": label % len(seeds),
            "seed": files.sample_seed(seeds, label),
        }
        for label in labels
    ]


def _cosine(vector, reference):
    unit = _unit(vector) if vector else None
    return None if unit is None else sum(left * right for left, right in zip(unit, reference))


def _mean(values):
    found = [value for value in values if value is not None]
    return sum(found) / len(found) if found else None


def margin(scores):
    found = [score for score in scores if isinstance(score, (int, float))]
    if not found:
        return None
    spread = statistics.stdev(found) if len(found) >= MEASURED_SPREAD_FROM else PRIOR_SPREAD
    return CONFIDENCE * spread / math.sqrt(len(found))


def scored_samples(run, row):
    stored = {sample["path"]: sample.get(SCORE) for sample in runs.samples_of(row) or []}
    return [{**sample, SCORE: stored.get(sample["path"])} for sample in samples(run, row)]


def score(run_id, vectors):
    run = runs.find(run_id)
    pending = [row for row in runs.checkpoints_of(run_id) if row["samples"] is None]
    if not pending:
        return runs.checkpoints_of(run_id)
    reference = _reference(run, vectors)
    listed = {row["id"]: samples(run, row) for row in pending}
    files = [sample["path"] for row in pending for sample in listed[row["id"]]] if reference is not None else []
    folder = monitor.folder(run_id)
    found = dict(zip(files, vectors([folder / path for path in files])))
    for row in pending:
        scored = [{**sample, SCORE: _cosine(found.get(sample["path"]), reference)} for sample in listed[row["id"]]]
        runs.score_checkpoint(row["id"], scored, _mean(sample[SCORE] for sample in scored))
    return runs.checkpoints_of(run_id)
