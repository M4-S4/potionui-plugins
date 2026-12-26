import importlib

PLUGIN_PACKAGE = f"{__name__.rsplit('.', 2)[0]}." if __name__.count(".") >= 2 else ""


def __getattr__(name):
    if name.startswith("_"):
        raise AttributeError(f"module {__name__} has no attribute {name}")
    return importlib.import_module(f"{PLUGIN_PACKAGE}engine.{name}")
