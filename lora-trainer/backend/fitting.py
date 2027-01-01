import math
import re
from copy import deepcopy

from .engine_modules import config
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
CARD_GB = 12
COMPUTED_VRAM_GB = (0, 16)
CARD_TOO_SMALL = "card_too_small"
IN_RAM = "blocks-in-ram"
KEPT = "blocks-kept"
KEPT_SUFFIX = re.compile(rf"-\d+-{KEPT}$")
KEPT_SHARE = 0.9
DEQUANTIZED = 2
ENCODER_MIB = 20480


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


def _name(adapter, denoiser_format):
    return f"{adapter.family.replace('_', '-')}-{denoiser_format}"


def kept_partly_in_ram(adapter, denoiser_format, preset_id):
    return preset_id.startswith(f"{_name(adapter, denoiser_format)}-") and preset_id.endswith(IN_RAM)


def base_id(preset_id):
    return preset_id and KEPT_SUFFIX.sub("", preset_id)


def _memory(adapter, side):
    return adapter.larger_resolutions.get(side, adapter)


def _computed(adapter, denoiser_format, path, side):
    usual = max(adapter.resolutions)
    return {
        "id": _name(adapter, denoiser_format),
        FORMAT: denoiser_format,
        "vram_gb": list(COMPUTED_VRAM_GB),
        "ram_gb_min": adapter.ram_gb_min,
        "gradient_checkpointing": config.ALL_BLOCKS,
        "offloaded_blocks": 0,
        "text_encoder_on_cpu": True,
        "decode_on_cpu": True,
        "compile": config.COMPILE_OFF,
        "lora_compute": config.COMPUTE_MODEL,
        MEASURED: {
            ESTIMATED: True,
            "card_gb": CARD_GB,
            "pixels": (side if side in adapter.larger_resolutions else usual) ** 2,
            RUN_PEAK: math.ceil(adapter.weight_bytes(path) / MIB + _memory(adapter, side).working_mib),
            "idle_mib": 0,
        },
    }


def _known(adapter, denoiser_format, path, side):
    if not adapter.memory_presets:
        return _computed(adapter, denoiser_format, path, side)
    found = next((preset for preset in adapter.memory_presets if preset[FORMAT] == denoiser_format), None)
    if found is not None:
        return deepcopy(found)
    weighed = next((preset for preset in adapter.memory_presets if WEIGHTS in preset[MEASURED]), None)
    if weighed is None:
        return None
    more = adapter.weight_bytes(path) / MIB - weighed[MEASURED][WEIGHTS]
    preset = _heavier(weighed, more, _name(adapter, denoiser_format))
    ram = weighed["ram_gb_min"] + max(0, math.ceil(more / MIB_PER_GB))
    return {**preset, FORMAT: denoiser_format, "ram_gb_min": ram}


def _offloaded(adapter, preset, path, room, side):
    blocks = [size / MIB for size in adapter.block_bytes(path)]
    staged = STAGED_BLOCKS * max(blocks, default=0)
    missing = preset_need_mib(preset) + staged - room
    freed = 0
    for count, size in enumerate(blocks, 1):
        freed += size
        if freed >= missing:
            fitted = _heavier(preset, staged - freed, f"{preset['id']}-{count}-{IN_RAM}")
            ram = preset["ram_gb_min"] + math.ceil(freed / MIB_PER_GB)
            return {**fitted, "offloaded_blocks": count, "compile": config.COMPILE_OFF, "ram_gb_min": ram}
    needed = math.ceil((missing - freed + room + DESKTOP_MIB) / MIB_PER_GB)
    at_side = f" at {side} pixels" if side in adapter.larger_resolutions else ""
    raise Invalid(
        CARD_TOO_SMALL,
        f"The graphics card has {round((room + DESKTOP_MIB) / MIB_PER_GB)} GB of memory and {adapter.label} needs about {needed} GB with this file{at_side}.",
    )


def _blocks_kept(adapter, preset, path, spare, side):
    copies = DEQUANTIZED if preset[FORMAT] == config.INT8_CONVROT else 0
    count = used = 0
    for size in reversed(adapter.block_bytes(path)):
        cost = _memory(adapter, side).kept_block_mib + copies * size / MIB
        if used + cost > spare:
            break
        count, used = count + 1, used + cost
    return count, used


def _roomy(adapter, preset, path, room, side):
    need = preset_need_mib(preset)
    decoding = DECODING_MIB if need + DECODING_MIB <= room else 0
    count, used = _blocks_kept(adapter, preset, path, room * KEPT_SHARE - need, side)
    fitted = _heavier(preset, max(used, decoding), f"{preset['id']}-{count}-{KEPT}")
    measured = preset[MEASURED]
    fitted[MEASURED][RENDER_PEAK] = measured.get(RENDER_PEAK, measured[RUN_PEAK]) + decoding
    return {
        **fitted, "unchecked_blocks": count, "decode_on_cpu": not decoding, "compile": config.COMPILE_BLOCKS,
        "text_encoder_gpu_min_free_mib": preset.get("text_encoder_gpu_min_free_mib", ENCODER_MIB),
    }


def choose(adapter, denoiser_format, path, total_mib, side=None):
    preset = _known(adapter, denoiser_format, path, side)
    if preset is None or total_mib is None:
        return preset
    low, high = (bound * MIB_PER_GB for bound in preset["vram_gb"])
    room = total_mib - DESKTOP_MIB
    tried = ESTIMATED not in preset[MEASURED] and total_mib >= low
    if not tried and preset_need_mib(preset) > room:
        return _offloaded(adapter, preset, path, room, side)
    return _roomy(adapter, preset, path, room, side) if total_mib > high else preset
