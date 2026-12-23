import json
import shutil
import tempfile
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

from src.plugin_api import generate_ulid

from . import access, companions, compat, dataset_items, dataset_versions, datasets, disk, fitting, gpu_guard, limits, paths, run_config, runs, settings, source, weights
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
NEVER_TRAINED = (
    "No LoRA of this model family was trained on a graphics card yet: its memory is computed from the size of the file, its time is unknown, "
    "and its settings were not tried."
)


def _engine():
    if __name__.count(".") >= 2:
        from ..engine import data, families
    else:
        from engine import data, families
    return SimpleNamespace(data=data, families=families)


def caption_styles():
    known = _engine().families
    return list(dict.fromkeys(known.get(name).caption_style for name in known.FAMILIES))


@contextmanager
def _scratch():
    root = paths.roots().datasets.parent / TMP_DIR
    root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=root))
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _family(request, known, fallback=None):
    family = request.get(FAMILY)
    if family is None:
        family = known[0] if len(known) == 1 else fallback
    if family not in known:
        raise Invalid("invalid_family", f"The model family must be one of {', '.join(known)}.")
    return family


def _layout(adapter, path, single):
    if adapter.single_file and not single:
        raise ValueError(f"{adapter.label} trains on one checkpoint file that holds its text encoder and its VAE")
    if single and not adapter.single_file:
        raise ValueError(f"{adapter.label} does not train on a checkpoint file")
    return adapter.layout(path)


def _reads(adapter, path, single):
    try:
        return _layout(adapter, path, single)
    except Exception:
        return None


def _family_of(engine, path, single):
    for family in engine.families.FAMILIES:
        if _reads(engine.families.get(family), path, single) is not None:
            return family
    return engine.families.FAMILIES[0]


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
        images.append(checks.ImageInput(item["id"], path, caption, tuple(variants)))
    return images


def _image_findings(user, dataset, recipe, buckets, style):
    from src.plugin_api import media

    items = [item for item in dataset_items.list_for(user, dataset["id"]) if item["state"] == dataset_items.ACTIVE]
    with _scratch() as folder:
        images = _copies(user, items, folder, style)
        with gpu_guard.own():
            return checks.check_images(
                images, recipe, dataset["trigger_word"], buckets, media.embed_images, media.detect_faces, style == dataset_items.PROSE,
            )


def _space_findings(user, free_bytes, needed_bytes):
    return [
        *checks.check_disk(free_bytes, needed_bytes),
        *checks.check_quota(disk.used_bytes(paths.roots().runs.parent), needed_bytes, settings.disk_quota_gb()),
        *limits.findings(user.id, needed_bytes),
    ]


def _plan(user, app, dataset_id, request):
    if not access.can_train(user):
        raise Forbidden(*datasets.TRAINING_NOT_ALLOWED)
    dataset = datasets.own(user, dataset_id)
    engine = _engine()
    recipe = RECIPES[dataset["recipe"]]
    found = weights.resolve(user, request.get("models"))
    single = weights.alone(request["models"])
    family = _family(request, engine.families.FAMILIES, _family_of(engine, found[weights.DENOISER]["path"], single))
    adapter = engine.families.get(family)
    origin = source.find(user, request.get(source.START_FROM), family, found[weights.DENOISER]["sha256"])
    options = run_config.settle(recipe, adapter, dataset, source.options(origin, request.get("options")))
    layouts = []
    findings = [
        *checks.check_core(compat.core_version(app), settings.force_unvalidated_core()),
        *checks.check_family(family, compat.training_status(app)),
        *checks.check_gpu(gpu_guard.free_mib()),
        *checks.check_weights(lambda path: layouts.append(_layout(adapter, path, single)), found[weights.DENOISER]["path"]),
        *_image_findings(user, dataset, recipe, Buckets(**run_config.buckets(adapter, options)), adapter.caption_style),
    ]
    plan = SimpleNamespace(
        findings=findings, options=options, found=found, estimate=None, free_bytes=None, version=None, config=None, origin=origin,
        caption_style=adapter.caption_style,
    )
    if not checks.summarize(findings).can_launch:
        return plan
    layout = layouts[0]
    denoiser = {**found[weights.DENOISER], run_config.FORMAT: layout.format}
    preset = fitting.choose(adapter, layout.format, denoiser["path"], gpu_guard.total_mib())
    plan.config = run_config.compose(adapter, recipe, dataset, options, {**found, weights.DENOISER: denoiser}, settings.max_run_hours(), source.init(origin), preset)
    plan.version = dataset_versions.freeze(user, dataset_id, adapter.caption_style)
    version_dir = paths.version_dir(paths.roots(), dataset_id, plan.version["id"])
    weight_paths = {role: entry["path"] for role, entry in found.items()}
    full = run_config.document({"id": PREFLIGHT_RUN_ID, "config": plan.config}, weight_paths, version_dir)
    with _scratch() as folder:
        config = run_config.parse(full, folder)
    items = engine.data.read_dataset(config.dataset, config.buckets)
    plan.estimate = disk.estimate_run_bytes(config, items, layout.targets, adapter.footprint)
    plan.free_bytes = disk.free_bytes(paths.roots().runs)
    findings.extend(_space_findings(user, plan.free_bytes, plan.estimate.total))
    return plan


def extension_findings(user, app, run, steps) -> list:
    engine = _engine()
    adapter = engine.families.get(run["config"][FAMILY])
    full = run_config.located({**run, "config": run_config.with_max_steps(run["config"], steps)})
    layouts = []
    findings = [
        *checks.check_core(compat.core_version(app), settings.force_unvalidated_core()),
        *checks.check_family(adapter.family, compat.training_status(app)),
        *checks.check_gpu(gpu_guard.free_mib()),
        *checks.check_weights(lambda path: layouts.append(adapter.layout(path)), Path(full["weights"][weights.DENOISER]["path"])),
    ]
    if not checks.summarize(findings).can_launch:
        return findings
    with _scratch() as folder:
        config = run_config.parse(full, folder)
    items = engine.data.read_dataset(config.dataset, config.buckets)
    needed = disk.estimate_run_bytes(config, items, layouts[0].targets, adapter.footprint).total
    return [*findings, *_space_findings(user, disk.free_bytes(paths.roots().runs), needed)]


def _needs(preset):
    measured = preset["measured"]
    speeds = measured.get("steps_per_second")
    return {
        "vram_mib": gpu_guard.preset_need_mib(preset),
        "ram_gb": preset["ram_gb_min"],
        "text_encoder_on_cpu": preset["text_encoder_on_cpu"],
        "text_encoder_gpu_min_free_mib": preset.get("text_encoder_gpu_min_free_mib"),
        "card_gb": measured["card_gb"],
        "steps_per_second": speeds and sum(speeds) / len(speeds),
        "estimated": measured.get(fitting.ESTIMATED, False),
        "preservation_slowdown": measured.get("preservation_slowdown"),
        "pixels": measured["pixels"],
    }


def _offered(engine, user, model_ids):
    adapters = [engine.families.get(family) for family in engine.families.FAMILIES]
    for model_id, path, single in weights.denoisers(user, model_ids):
        read = next(((adapter, layout) for adapter in adapters if (layout := _reads(adapter, path, single)) is not None), None)
        if read is not None:
            yield model_id, path, *read


def _note(adapter):
    if adapter.memory_presets:
        return None
    return f"{NEVER_TRAINED} {adapter.base_note}"


def _model(model_id, path, adapter, layout):
    refusal = run_config.missing_training_lora(adapter)
    try:
        preset = fitting.choose(adapter, layout.format, path, gpu_guard.total_mib())
    except Invalid as error:
        preset, refusal = None, error.message
    return {
        "model_id": model_id,
        FAMILY: adapter.family,
        run_config.FORMAT: layout.format,
        "single_file": adapter.single_file,
        "memory_preset": preset["id"] if preset and not refusal else None,
        "refusal": refusal,
        "note": _note(adapter),
        "needs": preset and _needs(preset),
    }


def base_models(user, request) -> dict:
    if not access.can_train(user):
        raise Forbidden(*datasets.TRAINING_NOT_ALLOWED)
    engine = _engine()
    offered = [_model(*found) for found in _offered(engine, user, request["model_ids"])]
    known = engine.families.FAMILIES
    family = _family(request, known, offered[0][FAMILY] if offered else known[0])
    adapter = engine.families.get(family)
    asked = {role: request.get(f"{role}_ids") or [] for role in adapter.preset_fields}
    return {
        FAMILY: family,
        "families": [{"id": name, "label": engine.families.get(name).label} for name in known],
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
