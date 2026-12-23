import asyncio
import json
from datetime import UTC, datetime

import pytest
from backend import checkpoints, gpu_guard, launcher, merge, monitor, queue, renders, routes_results, runs
from backend.errors import Conflict, Forbidden, NotFound
from engine.checkpoint import LORA_FILE
from hooks import generation_hooks

from .dataset_support import OTHER, OWNER, make_user
from .fixtures import FAKE_PATH, wait_until
from .gpu_support import card  # noqa: F401
from .result_support import checkpoint_path, finished, lora_state  # noqa: F401
from .run_support import at
from .weight_support import catalogue  # noqa: F401

FAKE_RENDER = "fake_render"
STEPS = (100, 200, 300)
NOW = datetime(2026, 3, 1, 12, 0, 0, tzinfo=UTC)
SHORT_GRACE = 0.3


@pytest.fixture
def drawing(card, monkeypatch, reaper):  # noqa: F811
    real_start = launcher.start
    started = []

    def start(run_dir, **options):
        engine = real_start(run_dir, module=FAKE_RENDER, python_path=FAKE_PATH, cwd=run_dir.parent, **options)
        reaper.track(engine.process, run_dir)
        started.append(options)
        return engine

    monkeypatch.setattr(launcher, "start", start)
    monkeypatch.setattr(renders, "JOBS", {})
    yield started
    for job in renders.JOBS.values():
        launcher.kill(job.engine)


@pytest.fixture
def reaper():
    from .fixtures import reaping

    yield from reaping()


@pytest.fixture
def world(finished, drawing):
    world = finished(steps=STEPS)
    merge.ensure(world.run["id"])
    return world


def merged_row(world):
    return next(row for row in runs.checkpoints_of(world.run["id"]) if checkpoints.is_merged(row))


def outcome(world, value):
    (world.folder / "fake_render.json").write_text(json.dumps({"outcome": value}), encoding="utf-8")


def start(world, checkpoint_id, user_id=OWNER):
    return renders.start(make_user(user_id), world.run["id"], checkpoint_id, NOW)


def settled(world):
    return wait_until(lambda: (lambda state: state if state["status"] != renders.RUNNING else None)(renders.state(world.run["id"])))


def refusal(kind, world, checkpoint_id, user_id=OWNER):
    with pytest.raises(kind) as caught:
        start(world, checkpoint_id, user_id)
    return caught.value


def test_a_merged_checkpoint_gets_its_samples_drawn_listed_and_scored_again(world, drawing):
    row = merged_row(world)

    begun = start(world, row["id"])

    assert (begun["checkpoint_id"], begun["status"]) == (row["id"], renders.RUNNING)
    assert drawing == [{"options": ("--render", row["path"]), "output_dir": renders.render_dir(world.run["id"], row["path"].rsplit("/", 1)[-1])}]
    ended = settled(world)
    assert (ended["status"], ended["done"], ended["total"], ended["message"]) == (renders.DONE, 2, 2, "")
    current = next(entry for entry in runs.checkpoints_of(world.run["id"]) if entry["id"] == row["id"])
    assert (current["samples"], current["identity_score"]) == (None, None)
    view = routes_results.checkpoint_view(runs.find(world.run["id"]), current)
    name = row["path"].rsplit("/", 1)[-1]
    assert [sample["path"] for sample in view["samples"]] == [f"samples/{name}-0.png", f"samples/{name}-1.png"]
    assert renders.busy() is False


def test_refining_draws_more_images_after_the_samples_and_lists_them_all_for_the_next_score(world, drawing):
    row = merged_row(world)
    start(world, row["id"])
    settled(world)
    drawing.clear()

    begun = renders.start(make_user(OWNER), world.run["id"], row["id"], NOW, refine=True)

    assert begun["refine"] is True
    assert drawing[0]["options"] == ("--render", row["path"], "--extra", str(renders.REFINE_IMAGES))
    ended = settled(world)
    assert (ended["status"], ended["done"], ended["total"]) == (renders.DONE, renders.REFINE_IMAGES, renders.REFINE_IMAGES)
    current = next(entry for entry in runs.checkpoints_of(world.run["id"]) if entry["id"] == row["id"])
    view = routes_results.checkpoint_view(runs.find(world.run["id"]), current)
    name = row["path"].rsplit("/", 1)[-1]
    labels = range(2 + renders.REFINE_IMAGES)
    assert current["samples"] is None
    assert [sample["path"] for sample in view["samples"]] == [f"samples/{name}-{label}.png" for label in labels]
    assert [sample["prompt_index"] for sample in view["samples"]] == [label % 2 for label in labels]


def test_a_checkpoint_without_samples_cannot_be_refined(world, drawing):
    with pytest.raises(Conflict) as caught:
        renders.start(make_user(OWNER), world.run["id"], merged_row(world)["id"], NOW, refine=True)

    assert caught.value.code == "no_samples_yet"
    assert (drawing, renders.JOBS) == ([], {})


def test_a_plain_drawing_says_it_is_not_a_refinement(world):
    assert start(world, merged_row(world)["id"])["refine"] is False


def test_a_render_that_fails_or_dies_says_so_and_scores_nothing_again(world):
    row = merged_row(world)
    for value, message in (("fail", "the device ran out of memory"), ("die", renders.ENDED)):
        outcome(world, value)
        start(world, row["id"])

        ended = settled(world)

        assert (ended["status"], ended["message"]) == (renders.FAILED, message)
        assert next(entry for entry in runs.checkpoints_of(world.run["id"]) if entry["id"] == row["id"])["samples"] == "[]"


def test_one_render_at_a_time_and_no_queued_run_starts_while_it_runs(world, trainers):
    outcome(world, "hang")
    start(world, merged_row(world)["id"])
    waiting = at(runs.QUEUED, owner=OTHER)

    assert refusal(Conflict, world, world.checkpoints[100]["id"]).code == "render_busy"
    assert renders.busy() is True
    assert queue.take() is None
    renders.evict(SHORT_GRACE)
    assert queue.take()["id"] == waiting["id"]


def test_a_generation_stops_the_render_which_says_to_draw_again(world):
    outcome(world, "hang")
    start(world, merged_row(world)["id"])
    job = renders.JOBS[world.run["id"]]

    renders.evict(SHORT_GRACE)

    assert not launcher.alive(job.engine)
    assert renders.state(world.run["id"])["status"] == renders.STOPPED
    assert renders.state(world.run["id"])["message"] == renders.YIELDED
    assert renders.busy() is False


def test_a_training_run_waiting_or_running_refuses_a_render(world, trainers):
    at(runs.QUEUED, owner=OTHER)

    assert refusal(Conflict, world, merged_row(world)["id"]).code == "training_running"
    assert renders.JOBS == {}


def test_a_generation_on_the_card_refuses_a_render(world, card):  # noqa: F811
    card.generating = True

    assert refusal(Conflict, world, merged_row(world)["id"]).code == "card_busy"
    assert renders.JOBS == {}


def test_too_little_free_memory_refuses_a_render(world, card):  # noqa: F811
    card.free_gb = 1.0

    assert refusal(Conflict, world, merged_row(world)["id"]).code == "not_enough_vram"
    assert renders.JOBS == {}


def test_a_render_is_admitted_against_the_free_memory_measured_for_drawing(world, monkeypatch):
    from backend import gpu_guard

    asked = []
    monkeypatch.setattr(gpu_guard, "admit", lambda run, render=False: asked.append(render))
    start(world, merged_row(world)["id"])

    assert asked == [True]
    assert settled(world)["status"] == renders.DONE


def test_a_local_generation_stops_the_render_before_it_starts(world, monkeypatch):
    outcome(world, "hang")
    start(world, merged_row(world)["id"])
    job = renders.JOBS[world.run["id"]]
    real_evict = renders.evict
    monkeypatch.setattr(renders, "evict", lambda: real_evict(SHORT_GRACE))

    asyncio.run(generation_hooks.hold(limit=0))

    assert not launcher.alive(job.engine)
    assert renders.state(world.run["id"])["status"] == renders.STOPPED
    assert gpu_guard.HOLDS == 0


@pytest.mark.parametrize("target", [runs.EXPORTING, runs.CANCELLED])
def test_a_run_exporting_or_cancelled_refuses_a_render(world, target):
    runs.transition(world.run["id"], target)

    assert refusal(Conflict, world, merged_row(world)["id"]).code == "run_not_selecting"


def test_a_checkpoint_gone_unknown_or_of_another_run_is_refused(world, finished):
    other = finished(owner=OTHER, steps=STEPS)
    (world.folder / checkpoint_path(100) / LORA_FILE).unlink()

    assert refusal(Conflict, world, world.checkpoints[100]["id"]).code == "checkpoint_file_missing"
    for foreign in (other.checkpoints[100]["id"], "unknown"):
        assert refusal(NotFound, world, foreign).code == "checkpoint_not_found"
    assert renders.JOBS == {}


def test_another_user_or_a_user_not_allowed_to_train_cannot_draw(world, monkeypatch):
    assert refusal(NotFound, world, merged_row(world)["id"], user_id=OTHER).code == "run_not_found"

    monkeypatch.setattr(renders.access, "can_train", lambda user: False)
    assert refusal(Forbidden, world, merged_row(world)["id"]).code == "training_not_allowed"


def test_a_run_without_render_has_no_render_state(world):
    assert renders.state(world.run["id"]) is None
    assert gpu_guard.HOLDS == 0 and monitor.ENGINES == {}
