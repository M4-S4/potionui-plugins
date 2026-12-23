import shutil
import threading
from dataclasses import dataclass
from types import SimpleNamespace

from . import access, datasets, identity, launcher, merge, runs
from .errors import Conflict, Forbidden, NotFound

RENDER_OPTION = "--render"
EXTRA_OPTION = "--extra"
REFINE_IMAGES = 8
LOCK = threading.Lock()
JOBS = {}
STOP_GRACE = 5.0
RUNNING = "running"
DONE = "done"
FAILED = "failed"
STOPPED = "stopped"
BUSY = ("render_busy", "Samples are already being drawn for a checkpoint. Wait until they are done.")
TRAINING = ("training_running", "A training run holds the graphics card. Draw samples once it has ended.")
CARD_BUSY = ("card_busy", "A generation is using the graphics card. Try again once it has finished.")
NOT_FINISHED = ("run_not_selecting", "Only a run that finished training and is not being exported can draw samples.")
NOT_OF_RUN = ("checkpoint_not_found", "This checkpoint does not belong to this run.")
NO_SAMPLES = ("no_samples_yet", "This checkpoint has no samples yet. Draw its samples before refining its score.")
FILE_MISSING = ("checkpoint_file_missing", "The file of this checkpoint is no longer there.")
LAUNCH_FAILED = ("render_not_started", "The engine could not be started to draw the samples.")
ENDED = "The engine stopped before the samples were drawn."
YIELDED = "A generation needed the graphics card, so the drawing stopped. Draw the samples again."


@dataclass
class Job:
    engine: object
    checkpoint_id: str
    folder: str
    refine: bool = False
    status: str = RUNNING
    message: str = ""


def _engine():
    if __name__.count(".") >= 2:
        from ..engine import protocol, run_files
    else:
        from engine import protocol, run_files
    return SimpleNamespace(protocol=protocol, run_files=run_files)


def _monitor():
    from . import monitor

    return monitor


def render_dir(run_id, folder):
    return _monitor().folder(run_id) / _engine().run_files.RENDERS_DIR / folder


def busy():
    with LOCK:
        return any(job.status == RUNNING for job in JOBS.values())


def _row(run_id, checkpoint_id):
    row = next((row for row in runs.checkpoints_of(run_id) if row["id"] == checkpoint_id), None)
    if row is None:
        raise NotFound(*NOT_OF_RUN)
    if not merge.exportable(_monitor().folder(run_id), row):
        raise Conflict(*FILE_MISSING)
    return row


def _admit(run, now):
    from . import gpu_guard

    if runs.in_states(runs.ACTIVE + (runs.QUEUED,)):
        raise Conflict(*TRAINING)
    if not gpu_guard.clear(now):
        raise Conflict(*CARD_BUSY)
    refusal = gpu_guard.admit(run, render=True)
    if refusal is not None:
        raise Conflict(*refusal)


def start(user, run_id, checkpoint_id, now, refine=False):
    run = runs.get(user, run_id)
    if not access.can_train(user):
        raise Forbidden(*datasets.TRAINING_NOT_ALLOWED)
    with LOCK:
        if run["state"] not in runs.EXPORTABLE:
            raise Conflict(*NOT_FINISHED)
        row = _row(run_id, checkpoint_id)
        if refine and not identity.samples(run, row):
            raise Conflict(*NO_SAMPLES)
        if any(job.status == RUNNING for job in JOBS.values()):
            raise Conflict(*BUSY)
        _admit(run, now)
        folder = row["path"].rsplit("/", 1)[-1]
        directory = render_dir(run_id, folder)
        shutil.rmtree(directory, ignore_errors=True)
        directory.mkdir(parents=True)
        try:
            extra = (EXTRA_OPTION, str(REFINE_IMAGES)) if refine else ()
            engine = launcher.start(_monitor().folder(run_id), options=(RENDER_OPTION, row["path"], *extra), output_dir=directory)
        except Exception:
            _monitor().LOGGER.exception("The engine could not be started to draw the samples of run %s", run_id)
            raise Conflict(*LAUNCH_FAILED) from None
        JOBS[run_id] = Job(engine, row["id"], folder, refine)
    return state(run_id)


def _progress(run_id, job):
    events = _engine().protocol.EventReader(render_dir(run_id, job.folder)).read()
    counts = [event for event in events if event["type"] == "count"]
    ended = [event for event in events if event["type"] == "finished"]
    errors = [event for event in events if event["type"] == "error"]
    done, total = (counts[-1]["done"], counts[-1]["total"]) if counts and counts[-1].get("phase") == "sampling" else (0, None)
    return done, total, (ended[-1]["status"] if ended else None), (errors[-1]["message"] if errors else "")


def _settle(run_id, job, status, message=""):
    job.status, job.message = status, message
    launcher.wait(job.engine, STOP_GRACE)
    launcher.kill(job.engine)
    if status == DONE:
        runs.unscore(job.checkpoint_id)


def state(run_id):
    with LOCK:
        job = JOBS.get(run_id)
        if job is None:
            return None
        done, total, ended, error = _progress(run_id, job)
        if job.status == RUNNING:
            if ended is not None:
                _settle(run_id, job, DONE if ended == DONE else FAILED, "" if ended == DONE else error or ENDED)
            elif not launcher.alive(job.engine):
                _settle(run_id, job, FAILED, ENDED)
        return {"checkpoint_id": job.checkpoint_id, "refine": job.refine, "status": job.status, "done": done, "total": total, "message": job.message}


def evict(grace=STOP_GRACE):
    with LOCK:
        for run_id, job in JOBS.items():
            if job.status == RUNNING:
                launcher.stop(job.engine, render_dir(run_id, job.folder), grace)
                job.status, job.message = STOPPED, YIELDED


def shutdown(grace=STOP_GRACE):
    evict(grace)
