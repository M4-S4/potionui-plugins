import math
import statistics

from . import checkpoints, cutouts, dataset_versions, faces, paths, runs
from .engine_modules import checkpoint, run_files
from .recipes import CUTOUT, FACE, IMAGE, JUDGE, RECIPES

SCORE = "score"
START = 0
CURVE_FILE = "likeness.json"
BASIS_FILE = "likeness-basis.txt"
PRIOR_SPREAD = 0.044
MEASURED_SPREAD_FROM = 5
CONFIDENCE = 1.96
ADDED_ANSWERS = 4
FACE_MODELS = ("face_detector", "face_embedder")
IMAGE_MODELS = ("image_embedder",)


def samples_folder(run_id):
    return paths.run_folder(run_id) / run_files.SAMPLES_DIR


def _unit(vector):
    norm = math.sqrt(sum(value * value for value in vector))
    return None if norm == 0 else [value / norm for value in vector]


def _vectors(images, detect_faces, embed_faces):
    if not images:
        return []
    largest = [dataset_versions.largest_face(found) for found in detect_faces(images)]
    shown = [(image, face["landmarks"]) for image, face in zip(images, largest) if face is not None]
    vectors = iter(embed_faces(shown) if shown else [])
    return [None if face is None else next(vectors) for face in largest]


def face_vectors(detect_faces, embed_faces):
    return lambda images: _vectors(images, detect_faces, embed_faces)


def image_vectors(embed_images):
    return lambda images: list(embed_images(images)) if images else []


def subject_vectors(embed_images):
    def vectors(images):
        subjects = [found.path for found in cutouts.of(images)] if images else []
        shown = [path for path in subjects if path is not None]
        embedded = iter(embed_images(shown) if shown else [])
        return [None if path is None else next(embedded) for path in subjects]

    return vectors


def recipe_of(run):
    return RECIPES[dataset_versions.manifest(run["dataset_version_id"])["recipe"]]


def reference_of(run, vectors):
    found = [vector for vector in vectors(dataset_versions.images(run["dataset_version_id"])) if vector]
    if not found:
        return None
    return _unit([sum(column) / len(found) for column in zip(*found)])


def basis(run):
    wanted = recipe_of(run).likeness
    if wanted != CUTOUT:
        return wanted
    folder = paths.run_folder(run["id"])
    if (folder / BASIS_FILE).is_file():
        return (folder / BASIS_FILE).read_text(encoding="utf-8")
    scored = (folder / CURVE_FILE).is_file() or any(row["identity_score"] is not None for row in runs.checkpoints_of(run["id"]))
    return CUTOUT if not scored and cutouts.model_file() is not None else IMAGE


def settle(run):
    if recipe_of(run).likeness == CUTOUT:
        (paths.run_folder(run["id"]) / BASIS_FILE).write_text(basis(run), encoding="utf-8")


def shown_basis(run):
    found = basis(run)
    return {"likeness": found, "whole_images": found == IMAGE and recipe_of(run).likeness == CUTOUT}


def models(run, media):
    found = basis(run)
    listed = [getattr(media, name)() for name in (FACE_MODELS if found == FACE else IMAGE_MODELS)]
    return [*listed, {"available": cutouts.model_file() is not None}] if found == CUTOUT else listed


def vectors_of(run, media):
    found = basis(run)
    if found == FACE:
        return face_vectors(faces.find, media.embed_faces)
    return (subject_vectors if found == CUTOUT else image_vectors)(media.embed_images)


def drawn(run, name):
    seeds = run["config"]["samples"]["seeds"]
    labels = sorted(
        label for label in (run_files.sample_label(path.name, name) for path in samples_folder(run["id"]).glob(f"{name}-*{run_files.PNG_SUFFIX}"))
        if label is not None
    )
    return [
        {
            "path": f"{run_files.SAMPLES_DIR}/{run_files.sample_name(name, label)}",
            "prompt_index": label % len(seeds),
            "seed": run_files.sample_seed(seeds, label),
        }
        for label in labels
    ]


def samples(run, row):
    return drawn(run, checkpoints.samples_name(row))


def start_samples(run):
    return drawn(run, checkpoint.step_name(START))


def likeness_to(vector, reference):
    unit = _unit(vector) if vector else None
    return None if unit is None else sum(left * right for left, right in zip(unit, reference))


def mean(values):
    found = [value for value in values if value is not None]
    return sum(found) / len(found) if found else None


def margin(scores):
    found = [score for score in scores if isinstance(score, (int, float))]
    if not found:
        return None
    spread = statistics.stdev(found) if len(found) >= MEASURED_SPREAD_FROM else PRIOR_SPREAD
    return CONFIDENCE * spread / math.sqrt(len(found))


def share_margin(scores):
    found = [score for score in scores if isinstance(score, (int, float))]
    if not found:
        return None
    answers = len(found) + ADDED_ANSWERS
    share = (sum(found) + ADDED_ANSWERS / 2) / answers
    return CONFIDENCE * math.sqrt(share * (1 - share) / answers)


def margin_of(run):
    return share_margin if recipe_of(run).likeness == JUDGE else margin


def scored_samples(run, row):
    stored = {sample["path"]: sample.get(SCORE) for sample in runs.samples_of(row) or []}
    return [{**sample, SCORE: stored.get(sample["path"])} for sample in samples(run, row)]


def score(run_id, vectors):
    run = runs.find(run_id)
    pending = [row for row in runs.checkpoints_of(run_id) if row["samples"] is None]
    if not pending:
        return runs.checkpoints_of(run_id)
    reference = reference_of(run, vectors)
    listed = {row["id"]: samples(run, row) for row in pending}
    files = [sample["path"] for row in pending for sample in listed[row["id"]]] if reference is not None else []
    folder = paths.run_folder(run_id)
    found = dict(zip(files, vectors([folder / path for path in files])))
    for row in pending:
        scored = [{**sample, SCORE: likeness_to(found.get(sample["path"]), reference)} for sample in listed[row["id"]]]
        runs.score_checkpoint(row["id"], scored, mean(sample[SCORE] for sample in scored))
    return runs.checkpoints_of(run_id)
