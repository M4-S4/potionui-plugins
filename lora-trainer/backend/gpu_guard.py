import logging
import threading
from contextlib import contextmanager
from datetime import timedelta

from . import preflight, settings

LOGGER = logging.getLogger("plugins.lora-trainer")
THIS_HOST = "this_host_gpu"
MIB_PER_GB = 1024
HEADROOM_MIB = 879
RUN_PEAK = "driver_peak_mib"
RENDER_PEAK = "render_peak_mib"
STATE = threading.Lock()
HOLDS = 0
OWN = 0
LAST_BUSY = None


def _local_backends():
    from src.plugin_api import backends

    return [entry for entry in backends.list_backends() if entry["execution_device"] == THIS_HOST]


def is_local(backend_id) -> bool:
    try:
        return any(entry["id"] == backend_id for entry in _local_backends())
    except Exception:
        LOGGER.exception("The backends could not be listed, the generation is treated as local")
        return True


def note(now) -> None:
    global LAST_BUSY
    with STATE:
        LAST_BUSY = now


def enter() -> None:
    global HOLDS
    with STATE:
        HOLDS += 1


def leave(now) -> None:
    global HOLDS, LAST_BUSY
    with STATE:
        HOLDS -= 1
        LAST_BUSY = now


def idle_seconds(now) -> float:
    with STATE:
        if HOLDS:
            return 0.0
        return float("inf") if LAST_BUSY is None else (now - LAST_BUSY).total_seconds()


def _models():
    from src.plugin_api import hooks

    return hooks.get_container().model_lifecycle


def clear(now) -> bool:
    from src.plugin_api import generation

    if HOLDS or generation.generation_active():
        note(now)
        return False
    if _models().stats()["active_leases"]:
        if not OWN:
            note(now)
        return False
    return LAST_BUSY is None or now - LAST_BUSY >= timedelta(seconds=settings.resume_delay_s())


def _families():
    if __name__.count(".") >= 2:
        from ..engine import families
    else:
        from engine import families
    return families


def current_preset(config):
    stored = config["memory_preset"]
    families = _families()
    try:
        presets = families.get(config.get("family")).memory_presets
    except families.EngineError:
        return stored
    return next((preset for preset in presets if preset["id"] == stored.get("id")), stored)


@contextmanager
def own():
    global OWN
    with STATE:
        OWN += 1
    try:
        yield
    finally:
        with STATE:
            OWN -= 1


def preset_need_mib(preset, peak=RUN_PEAK) -> int:
    measured = preset["measured"]
    return measured.get(peak, measured[RUN_PEAK]) - measured["idle_mib"] + HEADROOM_MIB


def needed_mib(run, peak=RUN_PEAK) -> int:
    return preset_need_mib(current_preset(run["config"]), peak)


def _smallest_mib(reading):
    readings = [entry[reading] for entry in _local_backends() if entry.get(reading) is not None]
    return int(min(readings) * MIB_PER_GB) if readings else None


def free_mib():
    return _smallest_mib("vram_free_gb")


def total_mib():
    return _smallest_mib("vram_total_gb")


def has_card() -> bool:
    try:
        return free_mib() is not None
    except Exception:
        LOGGER.exception("The backends could not be listed, the graphics card is taken as present")
        return True


def admit(run, render=False):
    peak, task = (RENDER_PEAK, preflight.DRAWING) if render else (RUN_PEAK, preflight.TRAINING)
    _models().invalidate()
    findings = preflight.check_vram(free_mib(), needed_mib(run, peak), task)
    return (findings[0].code, findings[0].message) if findings else None
