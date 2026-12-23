import json
from dataclasses import asdict
from types import SimpleNamespace

from . import access, datasets, monitor, planning, run_config, runs
from . import preflight as checks
from .errors import Conflict, Forbidden, Invalid

SECONDS_PER_HOUR = 3600
STEADY_SCHEDULERS = ("constant", "constant_with_warmup")
NO_TRAINING_STATE = ("no_training_state", "The training state of this run was cleaned up, so no step can be added to it.")
SCHEDULE_OVER = ("schedule_over", "The learning rate of this run fell to zero at its last step, so no step can be added to it.")
STEP_LIMIT = ("step_limit", "This run has reached the highest number of steps a run can have.")
TIME_SPENT = ("time_spent", "This run has used all the training time a run may take on this server.")


def _engine():
    if __name__.count(".") >= 2:
        from ..engine import checkpoint
    else:
        from engine import checkpoint
    return SimpleNamespace(checkpoint=checkpoint)


def _last(run):
    checkpoint = _engine().checkpoint
    found = checkpoint.latest_complete(monitor.folder(run["id"]))
    if found is None or not all((found[1] / name).is_file() for name in (checkpoint.LORA_FILE, checkpoint.OPTIMIZER_FILE, checkpoint.TRAINER_FILE)):
        return None
    step, path = found
    return step, json.loads((path / checkpoint.TRAINER_FILE).read_text(encoding=checkpoint.ENCODING))["elapsed_s"]


def _refusal(run, last):
    if last is None:
        return NO_TRAINING_STATE
    if run["config"]["optimizer"][run_config.SCHEDULER] not in STEADY_SCHEDULERS:
        return SCHEDULE_OVER
    step, elapsed = last
    if step >= run_config.MAX_STEPS_LIMIT:
        return STEP_LIMIT
    hours = run["config"]["training"]["max_hours"]
    return TIME_SPENT if hours and elapsed >= hours * SECONDS_PER_HOUR else None


def state(run):
    last = _last(run)
    refusal = _refusal(run, last)
    if refusal is not None:
        return {"refusal": refusal[1], "step": None, "max_added": 0, "seconds_per_step": None}
    step, elapsed = last
    return {"refusal": None, "step": step, "max_added": run_config.MAX_STEPS_LIMIT - step, "seconds_per_step": elapsed / step if step else None}


def add_steps(user, app, run_id, steps):
    run = runs.get(user, run_id)
    if not access.can_train(user):
        raise Forbidden(*datasets.TRAINING_NOT_ALLOWED)
    if run["state"] not in runs.EXPORTABLE:
        raise Conflict(*runs.NOT_EXTENDABLE)
    last = _last(run)
    refusal = _refusal(run, last)
    if refusal is not None:
        raise Conflict(*refusal)
    added = run_config.added_steps(steps, last[0])
    findings = [finding for finding in planning.extension_findings(user, app, run, added) if finding.severity == checks.BLOCKING]
    if findings:
        raise Invalid("preflight_failed", " ".join(finding.message for finding in findings), items=[asdict(finding) for finding in findings])
    return runs.extend(user, run_id, last[0], lambda config: run_config.with_max_steps(config, last[0] + added))
