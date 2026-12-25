from . import extra_loras, run_options

RECOMMENDED = "recommended"
QUICK = "quick"
TRIGGER_ONLY = "trigger_only"
QUICK_SHARE = 2 / 3
QUICK_SAMPLES = "fast"


def _quick(options, qualities):
    quality = QUICK_SAMPLES if QUICK_SAMPLES in qualities else options[run_options.SAMPLE_QUALITY]
    return {
        run_options.MAX_STEPS: round(options[run_options.MAX_STEPS] * QUICK_SHARE, -2),
        run_options.SAMPLE_QUALITY: quality,
        run_options.SAMPLES_AT_START: False,
        run_options.PRESERVATION: 0.0,
    }


def offered(recipe, adapter, dataset) -> list:
    options = run_options.settle(recipe, adapter, dataset, None)
    changes = {
        QUICK: _quick(options, extra_loras.profiles(adapter)),
        RECOMMENDED: {},
        TRIGGER_ONLY: {run_options.PRESERVATION: 1.0, run_options.PRESERVATION_EVERY: 1},
    }
    if recipe.preservation:
        del changes[TRIGGER_ONLY]
    return [{"id": name, "options": {**options, **changed}} for name, changed in changes.items()]
