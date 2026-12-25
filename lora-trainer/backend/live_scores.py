import json
import threading

from . import LOGGER, cutouts, gpu_guard, identity, monitor, paths, runs
from .engine_modules import checkpoint, protocol, run_files
from .recipes import CUTOUT

CPU = "cpu"
DRAWN = (protocol.PHASE, protocol.FINISHED)
LOCK = threading.Lock()


def rounds(run):
    count = len(run["config"]["samples"]["seeds"])
    found = {}
    for path in identity.samples_folder(run["id"]).glob(f"{checkpoint.STEP_PREFIX}*{run_files.PNG_SUFFIX}"):
        stem = path.name.rpartition("-")[0]
        match = checkpoint.STEP_PATTERN.fullmatch(stem)
        label = run_files.sample_label(path.name, stem) if match else None
        if label is not None and label < count:
            found.setdefault(int(match[1]), {})[label] = path
    return {step: [found[step][label] for label in range(count)] for step in sorted(found) if len(found[step]) == count}


def _path(run_id):
    return paths.run_folder(run_id) / identity.CURVE_FILE


def curve(run_id):
    path = _path(run_id)
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []


def _write(run_id, points):
    path = _path(run_id)
    staged = path.with_suffix(".tmp")
    staged.write_text(json.dumps(points), encoding="utf-8")
    staged.replace(path)


def available(run):
    from src.plugin_api import media

    here = all(model["available"] and model.get("device", CPU) == CPU for model in identity.models(run, media))
    return here and (identity.basis(run) != CUTOUT or cutouts.fits_in_memory())


def update(run_id):
    from src.plugin_api import media

    with LOCK:
        run = runs.find(run_id)
        known = curve(run_id)
        scored = {point["step"] for point in known}
        missing = {step: files for step, files in rounds(run).items() if step not in scored}
        if not missing or not available(run):
            return False
        identity.settle(run)
        vectors = identity.vectors_of(run, media)
        with gpu_guard.own():
            reference = identity.reference_of(run, vectors)
            if reference is None:
                return False
            for step, files in missing.items():
                scores = [identity.likeness_to(vector, reference) for vector in vectors(files)]
                known.append({"step": step, "score": identity.mean(scores), "margin": identity.margin(scores)})
        _write(run_id, sorted(known, key=lambda point: point["step"]))
        return True


def _follow(run_id):
    try:
        if update(run_id):
            monitor.publish(runs.find(run_id))
    except Exception:
        LOGGER.exception("The likeness of the samples of run %s could not be computed", run_id)


def on_event(run, event):
    if event is not None and event["type"] in DRAWN and event.get("phase", protocol.TRAINING) == protocol.TRAINING:
        threading.Thread(target=_follow, args=(run["id"],), daemon=True).start()


def start():
    if on_event not in monitor.SUBSCRIBERS:
        monitor.subscribe(on_event)


def stop():
    monitor.unsubscribe(on_event)
