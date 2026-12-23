import math
from copy import deepcopy

from .errors import Invalid
from .gpu_guard import MIB_PER_GB, RENDER_PEAK, RUN_PEAK, preset_need_mib

FORMAT = "format"
MEASURED = "measured"
ESTIMATED = "estimated"
WEIGHTS = "weights_mib"
SPEED = "steps_per_second"
SLOWDOWN = "preservation_slowdown"
DESKTOP_MIB = 1536
STAGED_BLOCKS = 2
DECODING_MIB = 4096
MIB = 1024 * 1024
CARD_TOO_SMALL = "card_too_small"


def _heavier(preset, mib, name):
    fitted = deepcopy(preset)
    measured = fitted[MEASURED]
    for peak in (RUN_PEAK, RENDER_PEAK):
        if peak in measured:
            measured[peak] = math.ceil(measured[peak] + mib)
    for timed in (SPEED, SLOWDOWN):
        measured.pop(timed, None)
    measured[ESTIMATED] = True
    return {**fitted, "id": name}


def _known(adapter, denoiser_format, path):
    found = next((preset for preset in adapter.memory_presets if preset[FORMAT] == denoiser_format), None)
    if found is not None:
        return deepcopy(found)
    weighed = next((preset for preset in adapter.memory_presets if WEIGHTS in preset[MEASURED]), None)
    if weighed is None:
        return None
    more = path.stat().st_size / MIB - weighed[MEASURED][WEIGHTS]
    preset = _heavier(weighed, more, f"{adapter.family.replace('_', '-')}-{denoiser_format}")
    ram = weighed["ram_gb_min"] + max(0, math.ceil(more / MIB_PER_GB))
    return {**preset, FORMAT: denoiser_format, "ram_gb_min": ram}


def _offloaded(adapter, preset, path, room):
    blocks = [size / MIB for size in adapter.block_bytes(path)]
    staged = STAGED_BLOCKS * max(blocks, default=0)
    missing = preset_need_mib(preset) + staged - room
    freed = 0
    for count, size in enumerate(blocks, 1):
        freed += size
        if freed >= missing:
            fitted = _heavier(preset, staged - freed, f"{preset['id']}-{count}-blocks-in-ram")
            ram = preset["ram_gb_min"] + math.ceil(freed / MIB_PER_GB)
            return {**fitted, "offloaded_blocks": count, "compile": "off", "ram_gb_min": ram}
    needed = math.ceil((missing - freed + room + DESKTOP_MIB) / MIB_PER_GB)
    raise Invalid(
        CARD_TOO_SMALL,
        f"The graphics card has {round((room + DESKTOP_MIB) / MIB_PER_GB)} GB of memory and {adapter.label} needs about {needed} GB with this file.",
    )


def choose(adapter, denoiser_format, path, total_mib):
    preset = _known(adapter, denoiser_format, path)
    if preset is None or total_mib is None:
        return preset
    low, high = (bound * MIB_PER_GB for bound in preset["vram_gb"])
    room = total_mib - DESKTOP_MIB
    tried = ESTIMATED not in preset[MEASURED] and total_mib >= low
    if not tried and preset_need_mib(preset) > room:
        return _offloaded(adapter, preset, path, room)
    if preset["decode_on_cpu"] and total_mib > high and preset_need_mib(preset) + DECODING_MIB <= room:
        return {**preset, "decode_on_cpu": False}
    return preset
