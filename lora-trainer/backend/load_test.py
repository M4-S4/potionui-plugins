from types import SimpleNamespace

from . import monitor, runs, weights
from .errors import Conflict, Forbidden

PHRASE = "portrait, natural light"
KEY_PREFIX = "lora-trainer-load-test-"
GENERATION_ID = "generation_id"
STATUS = "status"
UNKNOWN = "unknown"
RETRIED = ("completed", "failed", "cancelled", UNKNOWN)
NOT_EXPORTED = ("run_not_exported", "Only a run whose LoRA was exported can be tried in a test generation.")
REFUSED = "load_test_refused"
NOT_STARTED = ("load_test_not_started", "The server could not start the test generation.")


def _engine():
    if __name__.count(".") >= 2:
        from ..engine import families
    else:
        from engine import families
    return SimpleNamespace(families=families)


def request_for(run, previous=None):
    recipe = _engine().families.get(run["config"]["family"]).load_test
    dataset = run["config"]["dataset"]
    models = {role: run["config"]["weights"][role]["model_id"] for role in weights.ROLES}
    return recipe, {
        "preset_id": recipe.preset_id,
        "mode": recipe.mode,
        "prompt": f"{dataset['trigger']} {dataset['class_word']}, {PHRASE}",
        "form_data": recipe.form_data(**models, lora=run["output_model_id"]),
        "idempotency_key": f"{KEY_PREFIX}{run['id']}-{run['output_model_id']}" + (f"-{previous}" if previous else ""),
    }


async def _submit(user, run_id, recipe, request):
    from src.plugin_api import generation

    try:
        return await generation.submit_generation(user, request)
    except PermissionError:
        raise Forbidden(
            "load_test_preset_not_available",
            f"The {recipe.preset_name} preset is not available to this user, so the LoRA cannot be tried.",
        ) from None
    except (generation.FormBindingError, generation.FormNotFoundException) as error:
        raise Conflict(REFUSED, f"The server refused the test generation. {error}") from None
    except Exception:
        monitor.LOGGER.exception("The test generation of run %s could not be started", run_id)
        raise Conflict(*NOT_STARTED) from None


async def start(user, run_id):
    run = runs.get(user, run_id)
    if run["state"] != runs.DONE or not run["output_model_id"]:
        raise Conflict(*NOT_EXPORTED)
    previous = state(user, run)
    if previous is not None and previous[STATUS] not in RETRIED:
        return previous
    submitted = await _submit(user, run_id, *request_for(run, previous and previous[GENERATION_ID]))
    runs.load_tested(run_id, submitted[GENERATION_ID])
    return {name: submitted[name] for name in (GENERATION_ID, STATUS)}


def state(user, run):
    from src.plugin_api import generation

    generation_id = run[runs.LOAD_TEST]
    if generation_id is None:
        return None
    try:
        status = generation.generation_state(user, generation_id)[STATUS]
    except generation.GenerationNotFoundException:
        status = UNKNOWN
    return {GENERATION_ID: generation_id, STATUS: status}
