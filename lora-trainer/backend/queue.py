import logging

from . import runs
from .errors import TrainerError

LOGGER = logging.getLogger("plugins.lora-trainer")
LAUNCH_FAILED = ("launch_failed", "The training engine could not be started")


def active():
    return next(iter(runs.in_states(runs.ACTIVE)), None)


def waiting():
    return sorted(runs.in_states((runs.QUEUED,)), key=lambda run: (run["queued_at"], run["id"]))


def position(run_id):
    return next((index for index, run in enumerate(waiting()) if run["id"] == run_id), None)


def take():
    with runs.LOCK:
        line = waiting()
        if active() is not None or not line:
            return None
        return runs.transition(line[0]["id"], runs.PREPARING)


def pump(launch):
    while (run := take()) is not None:
        try:
            launch(run)
        except Exception as refused:
            LOGGER.exception("Run %s could not be launched", run["id"])
            known = isinstance(refused, TrainerError)
            runs.transition(run["id"], runs.FAILED, error=(refused.code, refused.message) if known else LAUNCH_FAILED)
            continue
        return run
    return None
