from . import access, companions, extra_loras, fitting, gpu_guard, run_options, weights
from .engine_modules import families
from .errors import Invalid

FAMILY = "family"
NEVER_TRAINED = (
    "No LoRA of this model family was trained on a graphics card yet: its memory is computed from the size of the file, its time is unknown, "
    "and its settings were not tried."
)
FEW_RUNS_ONLY = (
    "This model family was only trained in a few runs: its memory and its time were measured on a 12 GB card, "
    "the likeness of its LoRAs was not, and its settings may need changes."
)
ONE_PERSON_ONLY = (
    "This model family was only tried on one person: its memory, its time and the likeness of its LoRAs were measured on a 12 GB card, "
    "and its settings may need changes."
)


def caption_styles() -> list:
    return list(dict.fromkeys(families.get(name).caption_style for name in families.FAMILIES))


def layout(adapter, path, single):
    if adapter.single_file and not single:
        raise ValueError(f"{adapter.label} trains on one checkpoint file that holds its text encoder and its VAE")
    if single and not adapter.single_file:
        raise ValueError(f"{adapter.label} does not train on a checkpoint file")
    return adapter.layout(path)


def _match(path, single):
    for name in families.FAMILIES:
        adapter = families.get(name)
        try:
            return adapter, layout(adapter, path, single)
        except Exception:
            continue
    return None


def family_of(path, single):
    found = _match(path, single)
    return found[0].family if found else families.FAMILIES[0]


def family_asked(request, fallback):
    known = families.FAMILIES
    family = request.get(FAMILY)
    if family is None:
        family = known[0] if len(known) == 1 else fallback
    if family not in known:
        raise Invalid("invalid_family", f"The model family must be one of {', '.join(known)}.")
    return family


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


def _note(adapter):
    if adapter.settings_tried:
        return None
    if not (adapter.memory_presets or adapter.offloaded_speeds):
        tried = NEVER_TRAINED
    else:
        tried = ONE_PERSON_ONLY if adapter.likeness_tried else FEW_RUNS_ONLY
    return f"{tried} {adapter.base_note}"


def _larger(adapter, found, path):
    def needs(side):
        try:
            return _needs(fitting.choose(adapter, found.format, path, gpu_guard.total_mib(), side))
        except Invalid:
            return None

    return {"larger": {side: needs(side) for side in adapter.larger_resolutions}} if adapter.larger_resolutions else {}


def _model(model_id, path, adapter, found):
    refusal = extra_loras.missing_for_training(adapter)
    try:
        preset = fitting.choose(adapter, found.format, path, gpu_guard.total_mib())
    except Invalid as error:
        preset, refusal = None, error.message
    return {
        "model_id": model_id,
        FAMILY: adapter.family,
        fitting.FORMAT: found.format,
        "single_file": adapter.single_file,
        "caption_style": adapter.caption_style,
        "memory_preset": preset["id"] if preset and not refusal else None,
        "refusal": refusal,
        "note": _note(adapter),
        "needs": preset and {**_needs(preset), **_larger(adapter, found, path)},
    }


def _models(user, model_ids):
    matched = ((model_id, path, _match(path, single)) for model_id, path, single in weights.denoisers(user, model_ids))
    return [_model(model_id, path, *found) for model_id, path, found in matched if found]


def offered(user, request) -> dict:
    access.check_training(user)
    models = _models(user, request["model_ids"])
    known = families.FAMILIES
    family = family_asked(request, models[0][FAMILY] if models else known[0])
    adapter = families.get(family)
    asked = {role: request.get(f"{role}_ids") or [] for role in adapter.preset_fields}
    return {
        FAMILY: family,
        "families": [{"id": name, "label": families.get(name).label} for name in known],
        "models": models,
        "choices": run_options.choices(adapter),
        "sample_profiles": extra_loras.profiles(adapter),
        "companions": companions.fit(user, adapter, asked),
        "free_vram_mib": gpu_guard.free_mib(),
    }
