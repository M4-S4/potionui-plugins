from . import run_config

RECOMMENDED = "recommended"
QUICK = "quick"
TRIGGER_ONLY = "trigger_only"
QUICK_SHARE = 2 / 3
QUICK_SAMPLES = "fast"


def _quick(options, qualities):
    quality = QUICK_SAMPLES if QUICK_SAMPLES in qualities else options[run_config.SAMPLE_QUALITY]
    return {
        run_config.MAX_STEPS: round(options[run_config.MAX_STEPS] * QUICK_SHARE, -2),
        run_config.SAMPLE_QUALITY: quality,
        run_config.SAMPLES_AT_START: False,
    }


def offered(recipe, adapter, dataset) -> list:
    options = run_config.settle(recipe, adapter, dataset, None)
    changes = {
        QUICK: _quick(options, run_config.profiles(adapter)),
        RECOMMENDED: {},
        TRIGGER_ONLY: {run_config.PRESERVATION: 1.0, run_config.PRESERVATION_EVERY: 1},
    }
    return [{"id": name, "options": {**options, **changed}} for name, changed in changes.items()]
