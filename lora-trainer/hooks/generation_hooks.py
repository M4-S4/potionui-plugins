import asyncio
import logging
import time
from datetime import UTC, datetime

from src.plugin_api import HookContext

if __name__.count(".") >= 2:
    from ..backend import gpu_guard, monitor, renders, runs, settings
else:
    from backend import gpu_guard, monitor, renders, runs, settings

logger = logging.getLogger("plugins.lora-trainer")

WAITS_KEY = "__hook_blocking_waits__"
YIELD_LIMIT = 60.0
SECONDS_PER_HOUR = 3600.0
POLL = 0.2


def limit_of(ask: bool) -> float:
    return YIELD_LIMIT if ask else settings.max_run_hours() * SECONDS_PER_HOUR


async def hold(limit=None, poll=POLL) -> None:
    gpu_guard.enter()
    try:
        if await asyncio.to_thread(renders.busy):
            await asyncio.to_thread(renders.evict)
        ask = await asyncio.to_thread(settings.gpu_policy) == settings.GENERATION_FIRST
        deadline = time.monotonic() + (await asyncio.to_thread(limit_of, ask) if limit is None else limit)
        while await asyncio.to_thread(monitor.release, ask):
            if time.monotonic() >= deadline:
                if ask:
                    await asyncio.to_thread(monitor.evict, runs.GENERATION)
                return
            await asyncio.sleep(poll)
    except Exception:
        logger.exception("[LORA-TRAINER] Could not make the training run leave the card for a generation")
    finally:
        gpu_guard.leave(datetime.now(UTC))


def on_before_start(context: HookContext) -> HookContext:
    try:
        if gpu_guard.is_local(context.get("backend_id")):
            context.data[WAITS_KEY] = [*(context.data.get(WAITS_KEY) or []), hold()]
    except Exception:
        logger.exception("[LORA-TRAINER] Could not hold the generation for the training run")
    return context
