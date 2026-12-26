from datetime import UTC
from typing import Annotated, Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from src.plugin_api import User, get_current_active_user
from src.plugin_api.identity import ApiScope, key_scope

from . import base_models, checkpoints, estimates, monitor, paths, planning, run_options, runs, source, views
from .engine_modules import protocol
from .errors import Conflict
from .routes_common import answer
from .views import run_view

router = APIRouter()
GENERATE = [key_scope(ApiScope.GENERATE)]
DEFAULT_LIMIT = 500
MAX_LIMIT = 2000
CANDIDATES_LIMIT = 500
MAX_IDLE_MINUTES = 1440
NO_CHECKPOINT = ("no_checkpoint", "This run has no checkpoint to choose from. Resume it to train further.")
EVENTS_UNREADABLE = ("events_unreadable", "The events of this run cannot be read")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Models(Strict):
    denoiser: str
    text_encoder: Optional[str] = None
    vae: Optional[str] = None


class StartFrom(Strict):
    run_id: str
    checkpoint_id: str


class Plan(Strict):
    models: Models
    options: Dict[str, Any] = {}
    family: Optional[str] = None
    start_from: Optional[StartFrom] = None


class Start(Strict):
    at: Optional[AwareDatetime] = None
    idle_minutes: int = Field(0, ge=0, le=MAX_IDLE_MINUTES)


class NewRun(Plan):
    dataset_id: str
    start: Optional[Start] = None


class SampleNow(Strict):
    prompt: Any = None


class Periods(Strict):
    checkpoint_every: Any = None
    sample_every: Any = None


class Resume(Strict):
    learning_rate: Any = None


class Candidates(Strict):
    model_ids: List[Annotated[str, Field(min_length=1)]] = Field(max_length=2 * CANDIDATES_LIMIT)
    family: Optional[str] = None
    text_encoder_ids: List[Annotated[str, Field(min_length=1)]] = Field(default_factory=list, max_length=CANDIDATES_LIMIT)
    vae_ids: List[Annotated[str, Field(min_length=1)]] = Field(default_factory=list, max_length=CANDIDATES_LIMIT)


class Presets(Strict):
    family: str
    memory_preset: Optional[str] = None


def plan_of(body):
    return {**body.model_dump(include=set(Plan.model_fields)), "models": body.models.model_dump(exclude_none=True)}


def start_of(body):
    if body.start is None:
        return None
    return {"at": body.start.at and body.start.at.astimezone(UTC), "idle_minutes": body.start.idle_minutes}


def created(user, app, body):
    run = planning.create(user, app, body.dataset_id, plan_of(body), start=start_of(body))
    monitor.publish(run)
    return run_view(run)


def acted(run_id, outcome):
    run, signal = outcome
    if signal:
        monitor.request_stop(run_id)
    monitor.publish(run)
    return run_view(run)


def resumed(user, run_id, body):
    rate = None if body is None else body.learning_rate
    edit = None if rate is None else (lambda config: run_options.with_learning_rate(config, rate))
    run = runs.resume(user, run_id, edit)
    monitor.publish(run)
    return run_view(run)


def ended_early(user, run_id):
    state = runs.get(user, run_id)["state"]
    if state == runs.INTERRUPTED and not any(checkpoints.has_file(run_id, row) for row in runs.checkpoints_of(run_id)):
        raise Conflict(*NO_CHECKPOINT)
    run = runs.finish(user, run_id)
    monitor.publish(run)
    return run_view(run)


def steered(user, run_id, name, payload=None):
    run = runs.steer(user, run_id)
    monitor.command(run_id, name, payload)
    return run_view(run)


def sampled(user, run_id, body):
    prompt = None if body.prompt is None else run_options.sample_prompt(body.prompt)
    return steered(user, run_id, protocol.SAMPLE, {} if prompt is None else {"prompt": prompt})


def reperiod(user, run_id, body):
    raw = body.model_dump(exclude_none=True)
    run, running = runs.reconfigure(user, run_id, lambda config: run_options.with_periods(config, raw))
    if running:
        monitor.command(run_id, protocol.PERIODS, run_options.periods_of(run["config"]))
    monitor.publish(run)
    return run_view(run)


def line_ends(path, offset, count):
    with open(path, "rb") as handle:
        handle.seek(offset)
        lines = handle.read().splitlines(keepends=True)[:count]
    ends, position = [], offset
    for line in lines:
        position += len(line)
        ends.append(position)
    return ends


def events_page(user, run_id, offset, limit):
    runs.get(user, run_id)
    reader = protocol.EventReader(paths.run_folder(run_id), offset)
    try:
        events = reader.read()
    except protocol.EngineError:
        raise Conflict(*EVENTS_UNREADABLE) from None
    shown = []
    for index, event in enumerate(events):
        view = views.event_view(event)
        if view is None:
            continue
        shown.append(view)
        if len(shown) == limit:
            return {"events": shown, "offset": line_ends(reader.path, offset, index + 1)[index]}
    return {"events": shown, "offset": reader.offset}


@router.post("/datasets/{dataset_id}/preflight")
def preflight(dataset_id: str, body: Plan, request: Request, user: User = Depends(get_current_active_user)):
    return answer(lambda: planning.preflight(user, request.app, dataset_id, plan_of(body)))


@router.post("/datasets/{dataset_id}/presets")
def presets(dataset_id: str, body: Presets, user: User = Depends(get_current_active_user)):
    return answer(lambda: estimates.presets_for(user, dataset_id, body.family, body.memory_preset))


@router.post("/base-models")
def list_base_models(body: Candidates, user: User = Depends(get_current_active_user)):
    return answer(lambda: base_models.offered(user, body.model_dump()))


@router.get("/sources")
def list_sources(user: User = Depends(get_current_active_user)):
    return answer(lambda: source.offered(user))


@router.post("/runs", dependencies=GENERATE)
def create_run(body: NewRun, request: Request, user: User = Depends(get_current_active_user)):
    return answer(lambda: created(user, request.app, body))


@router.get("/runs")
def list_runs(user: User = Depends(get_current_active_user)):
    return answer(lambda: views.listed(user))


@router.get("/runs/{run_id}")
def read_run(run_id: str, user: User = Depends(get_current_active_user)):
    return answer(lambda: views.detailed(user, run_id))


@router.post("/runs/{run_id}/stop", dependencies=GENERATE)
def stop_run(run_id: str, user: User = Depends(get_current_active_user)):
    return answer(lambda: acted(run_id, runs.stop(user, run_id)))


@router.post("/runs/{run_id}/cancel", dependencies=GENERATE)
def cancel_run(run_id: str, user: User = Depends(get_current_active_user)):
    return answer(lambda: acted(run_id, runs.cancel(user, run_id)))


@router.post("/runs/{run_id}/resume", dependencies=GENERATE)
def resume_run(run_id: str, body: Optional[Resume] = None, user: User = Depends(get_current_active_user)):
    return answer(lambda: resumed(user, run_id, body))


@router.post("/runs/{run_id}/finish", dependencies=GENERATE)
def finish_run(run_id: str, user: User = Depends(get_current_active_user)):
    return answer(lambda: ended_early(user, run_id))


@router.post("/runs/{run_id}/checkpoint", dependencies=GENERATE)
def checkpoint_run(run_id: str, user: User = Depends(get_current_active_user)):
    return answer(lambda: steered(user, run_id, protocol.CHECKPOINT))


@router.post("/runs/{run_id}/sample", dependencies=GENERATE)
def sample_run(run_id: str, body: SampleNow, user: User = Depends(get_current_active_user)):
    return answer(lambda: sampled(user, run_id, body))


@router.post("/runs/{run_id}/periods", dependencies=GENERATE)
def change_periods(run_id: str, body: Periods, user: User = Depends(get_current_active_user)):
    return answer(lambda: reperiod(user, run_id, body))


@router.get("/runs/{run_id}/events")
def read_events(
    run_id: str,
    offset: int = Query(0, ge=0),
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    user: User = Depends(get_current_active_user),
):
    return answer(lambda: events_page(user, run_id, offset, limit))
