import json
import shutil
import tempfile
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

from src.plugin_api import generate_ulid

from . import (
    access, base_models, caption_types, compat, dataset_items, dataset_versions, datasets, disk, faces, fitting, gpu_guard, image_checks, limits, paths,
    run_config, run_options, runs, settings, source, tuning, weights,
)
from . import preflight as checks
from .engine_modules import config as engine_config
from .engine_modules import data, families
from .errors import Invalid
from .recipes import RECIPES

PREFLIGHT_RUN_ID = "preflight"


@contextmanager
def _scratch():
    root = paths.roots().tmp
    root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=root))
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _copies(user, items, folder, style):
    from src.plugin_api import media

    images = []
    for number, item in enumerate(items, start=1):
        target = folder / f"{number:04d}"
        try:
            media.copy_media_file(user, json.loads(item["media_ref"]), target)
            path = target
        except (media.MediaRefError, OSError):
            path = None
        caption, variants = dataset_items.caption_for(item, style), dataset_items.variants_for(item, style)
        images.append(image_checks.ImageInput(item["id"], path, caption, tuple(variants)))
    return images


def _image_findings(user, items, dataset, recipe, buckets, style):
    from src.plugin_api import media

    with _scratch() as folder:
        images = _copies(user, items, folder, style)
        with gpu_guard.own():
            return image_checks.check_images(
                images, recipe, dataset["trigger_word"], buckets, media.embed_images, faces.find, style == dataset_items.PROSE,
            )


def _caption_type_findings(items, dataset, style):
    others = [found for item in items if (found := caption_types.read(item).get(style))]
    if not others:
        return []
    wrote = " and ".join(RECIPES[name].label for name in dict.fromkeys(others))
    return [checks.Finding(
        "captions_of_another_type", checks.WARNING,
        f"{len(others)} of the captions were written for the type {wrote}, not {RECIPES[dataset['recipe']].label}, and may describe what this type should leave out. "
        "Write them again or keep them, in the Images tab.",
        detail={"count": len(others)},
    )]


def _space_findings(user, free_bytes, needed_bytes):
    return [
        *checks.check_disk(free_bytes, needed_bytes),
        *checks.check_quota(disk.used_bytes(paths.roots().runs.parent), needed_bytes, settings.disk_quota_gb()),
        *limits.findings(user.id, needed_bytes),
    ]


def _readiness(app, adapter, path, read):
    layouts = []
    findings = [
        *checks.check_core(compat.core_version(app), settings.force_unvalidated_core()),
        *checks.check_family(adapter.family, compat.training_status(app)),
        *checks.check_gpu(gpu_guard.free_mib()),
        *checks.check_weights(lambda file: layouts.append(read(file)), path),
    ]
    return findings, next(iter(layouts), None)


def _estimated(full, adapter, layout):
    with _scratch() as folder:
        config = run_config.parse(full, folder)
    items = data.read_dataset(config.dataset, config.buckets)
    return disk.estimate_run_bytes(config, items, layout.targets, adapter.footprint)


def _plan(user, app, dataset_id, request):
    access.check_training(user)
    dataset = datasets.own(user, dataset_id)
    found = weights.resolve(user, request.get("models"))
    denoiser = found[weights.DENOISER]
    single = weights.alone(request["models"])
    family = base_models.family_asked(request, base_models.family_of(denoiser["path"], single))
    adapter = families.get(family)
    items = dataset_items.active(user, dataset_id)
    recipe = tuning.tuned(RECIPES[dataset["recipe"]], adapter, len(items))
    origin = source.find(user, request.get(source.START_FROM), family, denoiser["sha256"])
    options = run_options.settle(recipe, adapter, dataset, source.options(origin, request.get("options")))
    findings, layout = _readiness(app, adapter, denoiser["path"], lambda path: base_models.layout(adapter, path, single))
    buckets = engine_config.Buckets(**run_config.buckets(adapter, options))
    findings += _image_findings(user, items, dataset, recipe, buckets, adapter.caption_style)
    findings += _caption_type_findings(items, dataset, adapter.caption_style)
    plan = SimpleNamespace(
        findings=findings, options=options, found=found, estimate=None, free_bytes=None, version=None, config=None, origin=origin,
        caption_style=adapter.caption_style,
    )
    if not checks.summarize(findings).can_launch:
        return plan
    preset = fitting.choose(adapter, layout.format, denoiser["path"], gpu_guard.total_mib(), run_options.largest_side(options))
    formatted = {**found, weights.DENOISER: {**denoiser, run_config.FORMAT: layout.format}}
    plan.config = run_config.compose(adapter, recipe, dataset, options, formatted, settings.max_run_hours(), source.init(origin), preset)
    plan.version = dataset_versions.freeze(user, dataset_id, adapter.caption_style)
    version_dir = paths.version_dir(paths.roots(), dataset_id, plan.version["id"])
    weight_paths = {role: entry["path"] for role, entry in found.items()}
    full = run_config.document({"id": PREFLIGHT_RUN_ID, "config": plan.config}, weight_paths, version_dir)
    plan.estimate = _estimated(full, adapter, layout)
    plan.free_bytes = disk.free_bytes(paths.roots().runs)
    findings.extend(_space_findings(user, plan.free_bytes, plan.estimate.total))
    return plan


def extension_findings(user, app, run, steps) -> list:
    adapter = families.get(run["config"]["family"])
    full = run_config.located({**run, "config": run_options.with_max_steps(run["config"], steps)})
    findings, layout = _readiness(app, adapter, Path(full["weights"][weights.DENOISER]["path"]), adapter.layout)
    if not checks.summarize(findings).can_launch:
        return findings
    needed = _estimated(full, adapter, layout).total
    return [*findings, *_space_findings(user, disk.free_bytes(paths.roots().runs), needed)]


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
        "caption_style": plan.caption_style,
    }


def create(user, app, dataset_id, request, start=None) -> dict:
    plan = _plan(user, app, dataset_id, request)
    if not checks.summarize(plan.findings).can_launch:
        blocking = [asdict(finding) for finding in plan.findings if finding.severity == checks.BLOCKING]
        raise Invalid("preflight_failed", "The run cannot start. See the findings.", items=blocking)
    denoiser = plan.found[weights.DENOISER]
    start = start or {}
    run_id = generate_ulid()
    with source.prepared(plan.origin, run_id):
        return runs.insert(
            user.id, plan.version["id"], denoiser["model_id"], denoiser["sha256"], plan.config,
            start_after=start.get("at"), idle_minutes=start.get("idle_minutes"), run_id=run_id,
        )
