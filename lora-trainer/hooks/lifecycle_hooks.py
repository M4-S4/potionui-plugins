from src.plugin_api import HookContext

if __name__.count(".") >= 2:
    from ..backend import LOGGER, PLUGIN_ID, live_scores, monitor, paths, renders, tables
else:
    from backend import LOGGER, PLUGIN_ID, live_scores, monitor, paths, renders, tables


def _prepare(steps) -> None:
    for what, step in steps:
        try:
            step()
            LOGGER.info("[LORA-TRAINER] Plugin %s ready", what)
        except Exception:
            LOGGER.exception("[LORA-TRAINER] Could not prepare the plugin's %s", what)


def on_boot(context: HookContext) -> HookContext:
    _prepare((("folders", lambda: paths.roots().ensure()), ("tables", tables.create_tables)))
    return context


def on_ready(context: HookContext) -> HookContext:
    _prepare((("live scores", live_scores.start), ("runs", monitor.reconcile), ("run monitor", monitor.start_watching)))
    return context


def on_disable(context: HookContext) -> HookContext:
    if context.get("plugin_id") != PLUGIN_ID:
        return context
    try:
        monitor.shutdown()
        live_scores.stop()
        renders.shutdown()
        LOGGER.info("[LORA-TRAINER] Training runs stopped")
    except Exception:
        LOGGER.exception("[LORA-TRAINER] Could not stop the training runs")
    return context
