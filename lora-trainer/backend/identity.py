import json
import math
import statistics
from types import SimpleNamespace

from . import dataset_versions, monitor, run_config, runs

SCORE = "score"
PRIOR_SPREAD = 0.044
MEASURED_SPREAD_FROM = 5
CONFIDENCE = 1.96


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
    loop = _engine().loop
    name = stem(row)
    seeds = run["config"]["samples"]["seeds"]
    labels = sorted(
        label for label in (loop.sample_label(path.name, name) for path in samples_folder(run["id"]).glob(f"{name}-*{loop.PNG_SUFFIX}"))
        if label is not None
    )
    return [
        {"path": f"{loop.SAMPLES_DIR}/{name}-{label}{loop.PNG_SUFFIX}", "prompt_index": label % len(seeds), "seed": loop.sample_seed(seeds, label)}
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
        scored = [{**sample, SCORE: _cosine(found.get(sample["path"]), reference)} for sample in listed[row["id"]]]
        runs.score_checkpoint(row["id"], scored, _mean(sample[SCORE] for sample in scored))
    return runs.checkpoints_of(run_id)
