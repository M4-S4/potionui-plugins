import json

import pytest

import src.plugin_api.limits as core_limits
from backend import checkpoints, compat, disk, gpu_guard, merge, purge, run_options, runs
from backend.extend import NO_TRAINING_STATE
from engine.checkpoint import COMPLETE_FILE, LORA_FILE, OPTIMIZER_FILE, TRAINER_FILE, merged_name
from engine.export import save_lora

from .dataset_support import OTHER, OWNER, make_user
from .result_support import checkpoint_path, finished, lora_state  # noqa: F401
from .run_support import ERROR, details
from .test_routes_runs import RUNS, data, published, refused, site, stops  # noqa: F401
from .weight_support import catalogue  # noqa: F401

VALIDATED = "0.4.0"
LAST = 200
ELAPSED = 500.0
PLENTY = 10**15


def save_state(world, step=LAST, elapsed=ELAPSED):
    folder = world.folder / checkpoint_path(step)
    (folder / OPTIMIZER_FILE).write_bytes(b"optimizer")
    (folder / TRAINER_FILE).write_text(json.dumps({"elapsed_s": elapsed}), encoding="utf-8")
    (folder / COMPLETE_FILE).touch()


@pytest.fixture
def world(finished, monkeypatch):
    monkeypatch.setattr(disk, "free_bytes", lambda path: PLENTY)
    monkeypatch.setattr(gpu_guard, "free_mib", lambda: PLENTY)
    monkeypatch.setattr(compat, "core_version", lambda app: VALIDATED)
    world = finished(side=64)
    save_state(world)
    return world


def url(world, page="extend"):
    return f"{RUNS}/{world.run['id']}/{page}"


def ask(site, world, steps=50, user=OWNER):
    return site(user).post(url(world), json={"steps": steps})


def extension(site, world):
    return data(site().get(url(world, "result")))["extension"]


def change_config(world, edit):
    from src.plugin_api import db

    config = runs.find(world.run["id"])["config"]
    edit(config)
    with db.get_cursor() as cursor:
        cursor.execute(f"UPDATE {runs.TABLE} SET config = ? WHERE id = ?", (json.dumps(config), world.run["id"]))


def export(world):
    runs.transition(world.run["id"], runs.EXPORTING)
    return runs.exported(world.run["id"], world.checkpoints[LAST]["id"], "lora-model-1")


def test_the_result_says_from_which_step_how_far_and_how_fast_a_run_can_go_on(site, world):
    assert extension(site, world) == {
        "refusal": None, "step": LAST, "max_added": run_options.MAX_STEPS_LIMIT - LAST, "seconds_per_step": ELAPSED / LAST,
    }


@pytest.mark.parametrize("exported", [False, True])
def test_steps_added_to_a_finished_run_queue_it_again_up_to_its_last_checkpoint_plus_those_steps(site, world, published, exported):
    if exported:
        export(world)

    view = data(ask(site, world, 50))

    assert (view["state"], view["config"]["training"]["max_steps"], view["finished_at"]) == (runs.QUEUED, LAST + 50, None)
    assert view["output_model_id"] == ("lora-model-1" if exported else None)
    assert [call[0]["id"] for call in published.calls] == [world.run["id"]]


def test_the_added_steps_start_without_the_delay_the_run_was_created_with(site, world):
    from src.plugin_api import db

    with db.get_cursor() as cursor:
        cursor.execute(f"UPDATE {runs.TABLE} SET idle_minutes = 30, start_after = ? WHERE id = ?", (runs._now(), world.run["id"]))

    view = data(ask(site, world))

    assert (view["start_after"], view["idle_minutes"]) == (None, None)


@pytest.mark.parametrize("steps", [0, -5, 1.5, True, "50", None, run_options.MAX_STEPS_LIMIT - LAST + 1])
def test_a_number_of_steps_out_of_bounds_is_refused_and_the_run_stays_finished(site, world, steps):
    refused(ask(site, world, steps), 400, "invalid_option")

    assert runs.find(world.run["id"]) == world.run


def test_a_run_without_its_training_state_says_so_and_takes_no_step(site, world):
    (world.folder / checkpoint_path(LAST) / OPTIMIZER_FILE).unlink()

    assert extension(site, world)["refusal"] == NO_TRAINING_STATE[1]
    refused(ask(site, world), 409, "no_training_state")


def test_a_cleaned_up_run_takes_no_step(site, world):
    export(world)
    purge.purge(make_user(OWNER), world.run["id"])

    refused(ask(site, world), 409, "no_training_state")


@pytest.mark.parametrize("scheduler, code", [("cosine", "schedule_over"), ("constant_with_warmup", None)])
def test_only_a_steady_learning_rate_can_go_on(site, world, scheduler, code):
    change_config(world, lambda config: config["optimizer"].update(scheduler=scheduler))

    if code is None:
        data(ask(site, world))
    else:
        refused(ask(site, world), 409, code)


def test_a_run_that_used_its_training_time_takes_no_step(site, world):
    save_state(world, elapsed=world.run["config"]["training"]["max_hours"] * 3600)

    refused(ask(site, world), 409, "time_spent")


@pytest.mark.parametrize("target", [runs.EXPORTING, runs.CANCELLED])
def test_a_run_being_exported_or_cancelled_takes_no_step(site, world, target):
    runs.transition(world.run["id"], target)

    refused(ask(site, world), 409, "run_not_selecting")


def test_steps_that_do_not_fit_on_the_disk_are_refused_with_the_reason(site, world, monkeypatch):
    monkeypatch.setattr(disk, "free_bytes", lambda path: 1)

    detail = refused(ask(site, world), 400, "preflight_failed")

    assert [item["code"] for item in detail["items"]] == ["not_enough_disk"]
    assert detail["message"] == detail["items"][0]["message"]
    assert runs.find(world.run["id"]) == world.run


def test_the_disk_check_counts_the_added_steps_only(site, world, monkeypatch):
    asked = []
    estimate = disk.estimate_run_bytes
    monkeypatch.setattr(disk, "estimate_run_bytes", lambda config, *rest: asked.append(config.training.max_steps) or estimate(config, *rest))

    data(ask(site, world, 50))

    assert asked == [50]


def test_another_user_cannot_add_steps(site, world):
    refused(ask(site, world, user=OTHER), 404, "run_not_found")


def requeued(site, world, *states):
    data(ask(site, world))
    for state in states:
        runs.transition(world.run["id"], state, **details(state))


@pytest.mark.parametrize("path", [(), (runs.PREPARING,), (runs.PREPARING, runs.CACHING, runs.TRAINING), (runs.PREPARING, runs.INTERRUPTED)])
def test_cancelling_the_added_steps_gives_the_finished_run_back_instead_of_losing_its_checkpoints(site, world, path):
    requeued(site, world, *path)

    assert runs.transition(world.run["id"], runs.CANCELLED)["state"] == runs.SELECTING


def test_a_failure_during_the_added_steps_gives_the_finished_run_back_with_its_error(site, world):
    requeued(site, world, runs.PREPARING, runs.CACHING, runs.TRAINING)

    run = runs.transition(world.run["id"], runs.FAILED, error=ERROR)

    assert (run["state"], run["error_code"], run["error_message"]) == (runs.SELECTING, *ERROR)
    assert data(site().get(url(world, "result")))["error_message"] == ERROR[1]


def test_a_finished_run_given_back_can_still_be_cancelled_for_good(site, world):
    requeued(site, world)
    runs.transition(world.run["id"], runs.CANCELLED)

    assert runs.transition(world.run["id"], runs.CANCELLED)["state"] == runs.CANCELLED


def test_the_added_checkpoints_get_their_own_merge_beside_the_first_one(site, world):
    merge.ensure(world.run["id"])
    requeued(site, world, runs.PREPARING, runs.CACHING, runs.TRAINING)
    added = checkpoint_path(250)
    (world.folder / added).mkdir()
    save_lora(world.folder / added / LORA_FILE, lora_state(), {})
    runs.absorb(world.run["id"], events_offset=0, checkpoints=[(250, added)])
    runs.transition(world.run["id"], runs.SELECTING)

    merge.ensure(world.run["id"])
    merge.ensure(world.run["id"])

    names = [row["path"].rsplit("/", 1)[-1] for row in runs.checkpoints_of(world.run["id"]) if checkpoints.is_merged(row)]
    assert sorted(names) == sorted([merged_name([100, 200]), merged_name([100, 200, 250])])
