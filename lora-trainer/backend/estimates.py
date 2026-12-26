from . import access, cards, dataset_items, datasets, fitting, gpu_guard, history, presets, tuning
from .engine_modules import families
from .errors import Invalid
from .recipes import RECIPES

SERVER = "server"
REFERENCE = "reference"
SCALED = "scaled"
OTHER = "other"
UNGUIDED_CFG = 1


def _span(seconds, factors):
    return [seconds * factor for factor in factors]


def _passes(profile):
    return profile["steps"] * (1 if profile["cfg"] <= UNGUIDED_CFG else 2)


def _reference_image(adapter, name):
    profiles = adapter.sample_profiles
    timed = name if families.PROFILE_MEASURED in profiles[name] else next(
        (other for other, profile in profiles.items() if families.PROFILE_MEASURED in profile), None,
    )
    if timed is None:
        return None
    found = profiles[timed][families.PROFILE_MEASURED]
    return found["seconds_per_image"] * _passes(profiles[name]) / _passes(profiles[timed]), found["side"], timed == name


def _images(adapter, own, factors, source, tried) -> dict:
    found = {}
    for name in adapter.sample_profiles:
        mine = {side: seconds for (profile, side), seconds in own.items() if profile == name}
        if mine:
            side = max(mine)
            found[name] = {"seconds": _span(mine[side], [1, 1]), "side": side, "source": SERVER}
            continue
        reference = _reference_image(adapter, name) if tried else None
        if reference is not None:
            seconds, side, timed = reference
            found[name] = {"seconds": _span(seconds, factors), "side": side, "source": source if timed else SCALED}
    return found


def _place(card):
    factors = cards.time_factors(card)
    if factors is None:
        return OTHER, [1, 1]
    return (REFERENCE if card == cards.REFERENCE else SCALED), factors


def _offloaded_speeds(adapter, preset_id, card):
    if card != cards.REFERENCE or not preset_id:
        return None
    return next((
        speeds for denoiser_format, speeds in adapter.offloaded_speeds.items()
        if fitting.kept_partly_in_ram(adapter, denoiser_format, preset_id)
    ), None)


def timing(adapter, preset_id, card) -> dict:
    base_id = fitting.base_id(preset_id)
    preset = next((preset for preset in adapter.memory_presets if preset["id"] == base_id), None)
    measured = {} if preset is None else preset["measured"]
    pixels = measured.get("pixels") or max(adapter.resolutions) ** 2
    slowdown = measured.get("preservation_slowdown")
    own = history.measured(adapter.family, preset_id, card, pixels, slowdown)
    source, factors = _place(card)
    speeds = _offloaded_speeds(adapter, preset_id, card) if preset is None else measured.get(fitting.SPEED)
    if own["seconds_per_step"] is not None:
        step = {"seconds": _span(own["seconds_per_step"], [1, 1]), "source": SERVER}
    elif speeds:
        step = {"seconds": _span(len(speeds) / sum(speeds), factors), "source": source}
    else:
        step = None
    return {
        "step": step,
        "pixels": pixels,
        "preservation_slowdown": slowdown,
        "images": _images(adapter, own["images"], factors, source, preset is not None or speeds is not None),
        "preparing_seconds": own["preparing_seconds"],
        "reference_card": cards.REFERENCE,
    }


def presets_for(user, dataset_id, family, preset_id) -> dict:
    access.check_training(user)
    dataset = datasets.own(user, dataset_id)
    if family not in families.FAMILIES:
        raise Invalid("invalid_family", f"The model family must be one of {', '.join(families.FAMILIES)}.")
    adapter = families.get(family)
    recipe = RECIPES[dataset["recipe"]]
    images = len(dataset_items.active(user, dataset_id))
    card = cards.installed()
    return {
        "presets": presets.offered(tuning.tuned(recipe, adapter, images), adapter, dataset),
        "basis": tuning.basis(recipe, adapter, images),
        "card": {"name": card, "total_mib": gpu_guard.total_mib()},
        "timing": timing(adapter, preset_id, card),
    }
