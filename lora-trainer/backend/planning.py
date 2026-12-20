import json
import shutil
import tempfile
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

from . import access, companions, compat, dataset_items, dataset_versions, datasets, disk, gpu_guard, paths, run_config, runs, settings, weights
from . import preflight as checks
from .captions import TMP_DIR
from .errors import Forbidden, Invalid
from .recipes import RECIPES

if __name__.count(".") >= 2:
    from ..engine.config import Buckets
else:
    from engine.config import Buckets

PREFLIGHT_RUN_ID = "preflight"
FAMILY = "family"


def _engine():
    if __name__.count(".") >= 2:
        from ..engine import data, families
    else:
        from engine import data, families
    return SimpleNamespace(data=data, families=families)


@contextmanager
def _scratch():
    root = paths.roots().datasets.parent / TMP_DIR
    root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=root))
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _family(request, known):
    family = request.get(FAMILY)
    if family is None and len(known) == 1:
        family = known[0]
    if family not in known:
        raise Invalid("invalid_family", f"The model family must be one of {', '.join(known)}.")
    return family


def _copies(user, items, folder):
    from src.plugin_api import media

    images = []
    for number, item in enumerate(items, start=1):
        target = folder / f"{number:04d}"
        try:
            media.copy_media_file(user, json.loads(item["media_ref"]), target)
            path = target
        except (media.MediaRefError, OSError):
            path = None
        images.append(checks.ImageInput(item["id"], path, item["caption"], tuple(dataset_items.variants_of(item))))
    return images


def _image_findings(user, dataset, recipe, buckets):
    from src.plugin_api import media

    items = [item for item in dataset_items.list_for(user, dataset["id"]) if item["state"] == dataset_items.ACTIVE]
    with _scratch() as folder:
        images = _copies(user, items, folder)
        with gpu_guard.own():
            return checks.check_images(images, recipe, dataset["trigger_word"], buckets, media.embed_images, media.detect_faces)


def _plan(user, app, dataset_id, request):
    if not access.can_train(user):
        raise Forbidden(*datasets.TRAINING_NOT_ALLOWED)
    dataset = datasets.own(user, dataset_id)
    engine = _engine()
    recipe = RECIPES[dataset["recipe"]]
    family = _family(request, engine.families.FAMILIES)
    adapter = engine.families.get(family)
    options = run_config.settle(recipe, adapter, dataset, request.get("options"))
    found = weights.resolve(user, request.get("models"))
    layouts = []
    findings = [
        *checks.check_core(compat.core_version(app), settings.force_unvalidated_core()),
        *checks.check_family(family, compat.training_status(app)),
        *checks.check_gpu(gpu_guard.free_mib()),
        *checks.check_weights(lambda path: layouts.append(adapter.layout(path)), found[weights.DENOISER]["path"]),
        *_image_findings(user, dataset, recipe, Buckets(**run_config.buckets(adapter, options))),
    ]
    plan = SimpleNamespace(findings=findings, options=options, found=found, estimate=None, free_bytes=None, version=None, config=None)
    if not checks.summarize(findings).can_launch:
        return plan
    layout = layouts[0]
    denoiser = {**found[weights.DENOISER], run_config.FORMAT: layout.format}
    plan.config = run_config.compose(adapter, recipe, dataset, options, {**found, weights.DENOISER: denoiser}, settings.max_run_hours())
    plan.version = dataset_versions.freeze(user, dataset_id)
    version_dir = paths.version_dir(paths.roots(), dataset_id, plan.version["id"])
    weight_paths = {role: entry["path"] for role, entry in found.items()}
    full = run_config.document({"id": PREFLIGHT_RUN_ID, "config": plan.config}, weight_paths, version_dir)
    with _scratch() as folder:
        config = run_config.parse(full, folder)
    items = engine.data.read_dataset(config.dataset, config.buckets)
    plan.estimate = disk.estimate_run_bytes(config, items, layout.targets, adapter.footprint)
    plan.free_bytes = disk.free_bytes(paths.roots().runs)
    findings.extend(checks.check_disk(plan.free_bytes, plan.estimate.total))
    findings.extend(checks.check_quota(disk.used_bytes(paths.roots().runs.parent), plan.estimate.total, settings.disk_quota_gb()))
    return plan


def _needs(preset):
    measured = preset["measured"]
    return {
        "vram_mib": gpu_guard.preset_need_mib(preset),
        "ram_gb": preset["ram_gb_min"],
        "text_encoder_on_cpu": preset["text_encoder_on_cpu"],
        "text_encoder_gpu_min_free_mib": preset.get("text_encoder_gpu_min_free_mib"),
        "card_gb": measured["card_gb"],
        "steps_per_second": sum(measured["steps_per_second"]) / len(measured["steps_per_second"]),
        "pixels": measured["pixels"],
    }


def base_models(user, request) -> dict:
    if not access.can_train(user):
        raise Forbidden(*datasets.TRAINING_NOT_ALLOWED)
    engine = _engine()
    family = _family(request, engine.families.FAMILIES)
    adapter = engine.families.get(family)
    presets = {preset[run_config.FORMAT]: preset for preset in adapter.memory_presets}
    offered = []
    for model_id, path in weights.denoisers(user, request["model_ids"]):
        try:
            layout = adapter.layout(path)
        except Exception:
            continue
        preset = presets.get(layout.format)
        offered.append({
            "model_id": model_id,
            run_config.FORMAT: layout.format,
            "memory_preset": preset and preset["id"],
            "needs": preset and _needs(preset),
        })
    asked = {role: request.get(f"{role}_ids") or [] for role in adapter.preset_fields}
    return {
        FAMILY: family,
        "models": offered,
        "choices": run_config.choices(adapter),
        "sample_profiles": run_config.profiles(adapter),
        "companions": companions.fit(user, adapter, asked),
        "free_vram_mib": gpu_guard.free_mib(),
    }


def _estimate(estimate):
    return None if estimate is None else {**asdict(estimate), "total": estimate.total}


def preflight(user, app, dataset_id, request) -> dict:
    plan = _plan(user, app, dataset_id, request)
    return {
        "can_launch": checks.summarize(plan.findings).can_launch,
        "findings": [asdict(finding) for finding in plan.findings],
        "options": plan.options,
        "estimate": _estimate(plan.estimate),
        "free_bytes": plan.free_bytes,
    }


def create(user, app, dataset_id, request) -> dict:
    plan = _plan(user, app, dataset_id, request)
    if not checks.summarize(plan.findings).can_launch:
        blocking = [asdict(finding) for finding in plan.findings if finding.severity == checks.BLOCKING]
        raise Invalid("preflight_failed", "The run cannot start. See the findings.", items=blocking)
    denoiser = plan.found[weights.DENOISER]
    run = runs.insert(user.id, plan.version["id"], denoiser["model_id"], denoiser["sha256"], plan.config)
    paths.run_dir(paths.roots(), run["id"]).mkdir(parents=True, exist_ok=True)
    return run
