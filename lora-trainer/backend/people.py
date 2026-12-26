import threading

from . import dataset_versions, faces, gpu_guard, identity, live_scores, paths, runs, sample_notes
from .engine_modules import run_files

LEAK = "person_leak"
BEFORE = "person_leak_before"
AVAILABLE = "people_available"
LEAK_FILE = "person-leak.json"
START = 0
LOCK = threading.Lock()


def vectors(images):
    from src.plugin_api import media

    return identity.face_vectors(faces.find, media.embed_faces)(images)


def _start(run):
    return [f"{run_files.SAMPLES_DIR}/{path.name}" for path in live_scores.rounds(run).get(START, [])]


def _drawn(run):
    listed = [sample["path"] for row in runs.checkpoints_of(run["id"]) for sample in identity.samples(run, row)]
    return list(dict.fromkeys([*_start(run), *listed]))


def _closest(vector, known):
    return max((identity.likeness_to(vector, person) for person in known), default=None) if vector else None


def available():
    from src.plugin_api import media

    return all(getattr(media, name)()["available"] for name in identity.FACE_MODELS)


def update(run):
    with LOCK:
        found = sample_notes.read(run["id"], LEAK_FILE)
        missing = [path for path in _drawn(run) if path not in found]
        if not missing:
            return
        folder = paths.run_folder(run["id"])
        with gpu_guard.own():
            known = [vector for vector in vectors(dataset_versions.images(run["dataset_version_id"])) if vector]
            drawn = vectors([folder / path for path in missing]) if known else [None] * len(missing)
        found.update({path: _closest(vector, known) for path, vector in zip(missing, drawn)})
        sample_notes.write(run["id"], LEAK_FILE, found)


def before(run):
    found = sample_notes.read(run["id"], LEAK_FILE)
    return identity.mean(found.get(path) for path in _start(run)) if found else None


def leak(run, samples):
    found = sample_notes.read(run["id"], LEAK_FILE)
    return identity.mean(found.get(sample["path"]) for sample in samples)
