import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from src.plugin_api import User, get_current_active_user

from . import cache, datasets, export, extend, gpu_guard, identity, load_test, losses, merge, monitor, purge, renders, runs, weights
from .errors import Conflict, NotFound, TrainerError
from .routes_common import answer, refused, wrap
from .routes_runs import GENERATE, Strict, dataset_id_of, dataset_of, run_view

router = APIRouter()
RESULT_STATES = (runs.SELECTING, runs.EXPORTING, runs.DONE)
CHECKPOINT_FIELDS = ("id", "step", "identity_score")
EXPORTABLE = "exportable"
PNG = "image/png"
LIKENESS = "likeness"
MERGED_STEPS = "merged_steps"
FINISHED_SHOWN = 5


class Choice(Strict):
    checkpoint_id: str
    name: str


class Merge(Strict):
    checkpoint_ids: list[str]


class Extension(Strict):
    steps: Any


class Drawing(Strict):
    refine: bool = False


def checkpoint_view(run, row):
    fields = {
        **{name: row[name] for name in CHECKPOINT_FIELDS},
        EXPORTABLE: merge.exportable(monitor.folder(run["id"]), row),
        "samples": (listed := identity.scored_samples(run, row)),
        "identity_margin": identity.margin(sample[identity.SCORE] for sample in listed),
    }
    return {**fields, MERGED_STEPS: (merge.steps_of(run["id"], row) or []) if merge.is_merged(row) else None}


def result(user, run_id):
    run = runs.get(user, run_id)
    if run["state"] not in RESULT_STATES:
        raise Conflict("run_not_finished", "This run has not finished training yet.")
    return {
        **run_view(run),
        "checkpoints": [checkpoint_view(run, row) for row in runs.checkpoints_of(run_id)],
        "load_test": load_test.state(user, run),
        "render": renders.state(run_id),
        "extension": extend.state(run),
        export.FILE: weights.file_name(run["output_model_id"]),
    }


def scored(user, run_id):
    from src.plugin_api import media

    result(user, run_id)
    merge.ensure(run_id)
    run = runs.find(run_id)
    models, vectors = identity.scorer(run, media)
    available = all(getattr(media, name)()["available"] for name in models)
    if available:
        with gpu_guard.own():
            identity.score(run_id, vectors)
    return {**result(user, run_id), "identity_available": available, LIKENESS: identity.recipe_of(run).likeness}


def exported(user, run_id, choice):
    outcome = export.export(user, run_id, choice.checkpoint_id, choice.name)
    monitor.publish(outcome)
    return {**run_view(outcome), **{name: outcome[name] for name in (export.FILE, export.TAGGED)}}


def merged(user, run_id, checkpoint_ids):
    merge.create(user, run_id, checkpoint_ids)
    return result(user, run_id)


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
    ended = sorted(
        (
            run for run in runs.list_for(user)
            if run["state"] in RESULT_STATES and (dataset_id is None or dataset_id_of(run) == dataset_id)
        ),
        key=lambda run: run["state"] == runs.DONE,
    )
    owned = {dataset["id"]: dataset for dataset in datasets.list_for(user)}
    shown = ended if everything else ended[:FINISHED_SHOWN]
    return {"total": len(ended), "runs": [{**run_view(run), "dataset": dataset_of(owned, run)} for run in shown]}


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
    return await asyncio.to_thread(answer, lambda: scored(user, run_id))


@router.post("/runs/{run_id}/export")
async def export_run(run_id: str, choice: Choice, user: User = Depends(get_current_active_user)):
    return await asyncio.to_thread(answer, lambda: exported(user, run_id, choice))


@router.post("/runs/{run_id}/merges")
async def merge_checkpoints(run_id: str, chosen: Merge, user: User = Depends(get_current_active_user)):
    return await asyncio.to_thread(answer, lambda: merged(user, run_id, chosen.checkpoint_ids))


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
