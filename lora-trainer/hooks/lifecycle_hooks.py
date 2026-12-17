import logging

from src.plugin_api import HookContext

if __name__.count(".") >= 2:
    from ..backend import paths, tables
else:
    from backend import paths, tables

logger = logging.getLogger("plugins.lora-trainer")


def _prepare_folders() -> None:
    paths.roots().ensure()


def _create_tables() -> None:
    tables.create_tables()


def on_boot(context: HookContext) -> HookContext:
    for what, step in (("folders", _prepare_folders), ("tables", _create_tables)):
        try:
            step()
            logger.info("[LORA-TRAINER] Plugin %s ready", what)
        except Exception:
            logger.exception("[LORA-TRAINER] Could not prepare the plugin's %s", what)
    return context
