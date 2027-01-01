import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from src.plugin_api import User, get_current_active_user

from . import cache, checkpoints, export, extend, film, gpu_guard, identity, judge, live, load_test, losses, merge, monitor, people, purge, removal, renders, runs, views, weights
from .errors import Conflict, NotFound, TrainerError
from .recipes import JUDGE
from .routes_common import answer, refused, wrap
from .routes_runs import GENERATE, Strict
from .views import run_view

router = APIRouter()
CHECKPOINT_FIELDS = ("id", "step", "identity_score")
PNG = "image/png"
MP4 = "video/mp4"
FINISHED_SHOWN = 5
PROBLEM = "score_problem"
FREED = "freed_bytes"


class Choice(Strict):
    checkpoint_id: str
    name: str


class Merge(Strict):
    checkpoint_ids: list[str]


class Removal(Strict):
    checkpoint_ids: list[str]


class Extension(Strict):
    steps: Any


class Drawing(Strict):
    refine: bool = False


def checkpoint_view(run, row, margin=identity.margin):
    samples = identity.scored_samples(run, row)
    return {
        **{name: row[name] for name in CHECKPOINT_FIELDS},
        "exportable": checkpoints.has_file(run["id"], row),
        purge.BYTES: checkpoints.size(run["id"], row),
        "samples": samples,
        "identity_margin": margin(sample[identity.SCORE] for sample in samples),
        people.LEAK: people.leak(run, samples),
        "merged_steps": (checkpoints.merged_steps(run["id"], row) or []) if checkpoints.is_merged(row) else None,
    }


def result(user, run_id):
    run = runs.get(user, run_id)
    if run["state"] not in runs.TRAINED:
        raise Conflict("run_not_finished", "This run has not finished training yet.")
    margin = identity.margin_of(run)
    return {
        **run_view(run),
        "checkpoints": [checkpoint_view(run, row, margin) for row in runs.checkpoints_of(run_id)],
        people.BEFORE: people.before(run),
        "start_samples": identity.start_samples(run),
        "load_test": load_test.state(user, run),
        "render": renders.state(run_id),
        "extension": extend.state(run),
        export.FILE: weights.file_name(run["output_model_id"]),
        views.BASE_MODEL: views.base_model(run),
    }


def ready(user, run_id):
    result(user, run_id)
    merge.ensure(run_id)
    return runs.find(run_id)


def _compared(run):
    from src.plugin_api import media

    available = all(model["available"] for model in identity.models(run, media))
    if available:
        identity.settle(run)
        with gpu_guard.own():
            identity.score(run["id"], identity.vectors_of(run, media))
    return available


def _watched(run):
    if not identity.recipe_of(run).shows_people:
        return {}
    available = people.available()
    if available:
        people.update(run)
    return {people.AVAILABLE: available}


async def scored(user, run_id):
    run = await asyncio.to_thread(ready, user, run_id)
    judged = identity.recipe_of(run).likeness == JUDGE
    problem = await judge.score(user, run) if judged else ""
    available = not problem if judged else await asyncio.to_thread(_compared, run)
    watched = await asyncio.to_thread(_watched, run)
    outcome = await asyncio.to_thread(result, user, run_id)
    return {**outcome, "identity_available": available, PROBLEM: problem, **watched, **identity.shown_basis(run)}


def exported(user, run_id, choice):
    outcome = export.export(user, run_id, choice.checkpoint_id, choice.name)
    monitor.publish(outcome)
    return {**run_view(outcome), **{name: outcome[name] for name in (export.FILE, export.TAGGED)}}


def merged(user, run_id, checkpoint_ids):
    merge.create(user, run_id, checkpoint_ids)
    return result(user, run_id)


def removed(user, run_id, checkpoint_ids):
    freed = removal.remove(user, run_id, checkpoint_ids)
    return {**result(user, run_id), FREED: freed}


def extended(user, app, run_id, steps):
    run = extend.add_steps(user, app, run_id, steps)
    monitor.publish(run)
    return run_view(run)


def drawn(user, run_id, checkpoint_id, refine):
    renders.start(user, run_id, checkpoint_id, datetime.now(UTC), refine)
    return result(user, run_id)


def sample_file(user, run_id, name):
    runs.get(user, run_id)
    path = identity.samples_folder(run_id) / name
    if Path(name).name != name or not path.is_file():
        raise NotFound("sample_not_found", "This sample does not exist.")
    return path


def finished(user, everything, dataset_id=None):
    ended = [
        run for run in runs.list_for(user)
        if run["state"] in runs.TRAINED and (dataset_id is None or views.dataset_id_of(run) == dataset_id)
    ]
    ended.sort(key=lambda run: run["state"] == runs.DONE)
    return {"total": len(ended), "runs": views.with_datasets(user, ended if everything else ended[:FINISHED_SHOWN])}


@router.get("/finished")
def list_finished(
    everything: bool = Query(False, alias="all"), dataset_id: str | None = None, user: User = Depends(get_current_active_user),
):
    return answer(lambda: finished(user, everything, dataset_id))


@router.get("/runs/{run_id}/result")
def read_result(run_id: str, user: User = Depends(get_current_active_user)):
    return answer(lambda: result(user, run_id))


@router.post("/runs/{run_id}/scores")
async def score_run(run_id: str, user: User = Depends(get_current_active_user)):
    try:
        return wrap(await scored(user, run_id))
    except TrainerError as error:
        raise refused(error) from None


@router.post("/runs/{run_id}/export")
async def export_run(run_id: str, choice: Choice, user: User = Depends(get_current_active_user)):
    return await asyncio.to_thread(answer, lambda: exported(user, run_id, choice))


@router.post("/runs/{run_id}/merges")
async def merge_checkpoints(run_id: str, chosen: Merge, user: User = Depends(get_current_active_user)):
    return await asyncio.to_thread(answer, lambda: merged(user, run_id, chosen.checkpoint_ids))


@router.post("/runs/{run_id}/checkpoints/delete")
async def delete_checkpoints(run_id: str, chosen: Removal, user: User = Depends(get_current_active_user)):
    return await asyncio.to_thread(answer, lambda: removed(user, run_id, chosen.checkpoint_ids))


@router.post("/runs/{run_id}/extend", dependencies=GENERATE)
def extend_run(run_id: str, body: Extension, request: Request, user: User = Depends(get_current_active_user)):
    return answer(lambda: extended(user, request.app, run_id, body.steps))


@router.post("/runs/{run_id}/checkpoints/{checkpoint_id}/samples", dependencies=GENERATE)
async def draw_samples(run_id: str, checkpoint_id: str, drawing: Drawing | None = None, user: User = Depends(get_current_active_user)):
    refine = drawing is not None and drawing.refine
    return await asyncio.to_thread(answer, lambda: drawn(user, run_id, checkpoint_id, refine))


@router.post("/runs/{run_id}/load-test", dependencies=GENERATE)
async def load_test_run(run_id: str, user: User = Depends(get_current_active_user)):
    try:
        return wrap(await load_test.start(user, run_id))
    except TrainerError as error:
        raise refused(error) from None


@router.get("/runs/{run_id}/losses")
def read_losses(run_id: str, user: User = Depends(get_current_active_user)):
    return answer(lambda: losses.for_run(user, run_id))


@router.get("/runs/{run_id}/live")
def read_live(run_id: str, user: User = Depends(get_current_active_user)):
    return answer(lambda: live.for_run(user, run_id))


@router.get("/runs/{run_id}/film")
async def read_film(run_id: str, sample: int = Query(0, ge=0), user: User = Depends(get_current_active_user)):
    try:
        path = await asyncio.to_thread(film.make, user, run_id, sample)
    except TrainerError as error:
        raise refused(error) from None
    return FileResponse(path, media_type=MP4)


@router.get("/runs/{run_id}/samples/{name}")
def read_sample(run_id: str, name: str, user: User = Depends(get_current_active_user)):
    try:
        path = sample_file(user, run_id, name)
    except TrainerError as error:
        raise refused(error) from None
    return FileResponse(path, media_type=PNG)


@router.get("/runs/{run_id}/purge")
def read_purge(run_id: str, user: User = Depends(get_current_active_user)):
    return answer(lambda: purge.estimate(user, run_id))


@router.post("/runs/{run_id}/purge")
async def purge_run(run_id: str, user: User = Depends(get_current_active_user)):
    return await asyncio.to_thread(answer, lambda: purge.purge(user, run_id))


@router.get("/cache")
def read_cache(user: User = Depends(get_current_active_user)):
    return answer(lambda: cache.size(user))


@router.post("/cache/clear")
async def clear_cache(user: User = Depends(get_current_active_user)):
    return await asyncio.to_thread(answer, lambda: cache.clear(user))
