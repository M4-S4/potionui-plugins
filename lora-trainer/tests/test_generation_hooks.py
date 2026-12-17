import asyncio
import logging
from datetime import UTC, datetime, timedelta

from backend import gpu_guard, launcher, monitor, runs
from engine.protocol import FINISHED, RELEASED, STARTED, YIELDED
from hooks import generation_hooks
from src.plugin_api import HookContext

from .conftest import store_settings
from .dataset_support import TRAINERS
from .fixtures import events_of, of_type
from .gpu_support import LOCAL, REMOTE
from .run_support import create
from .test_monitor import card, engines, folder, fresh_state, options, reaper, ticking, until_state  # noqa: F401

WAITS = "__hook_blocking_waits__"
LOGGER = "plugins.lora-trainer"
LONG_RUN = {"steps": 1000, "step_seconds": 0.02, "checkpoint_every": 1000}
PROTECTED = {"allowed_group": TRAINERS, "gpu_policy": "protected_run"}


def context(backend_id=LOCAL, **data):
    return HookContext(
        hook_name="generation.before_start", plugin_id="system",
        data={"generation_id": "generation-1", "backend_id": backend_id, "form_data": {}, **data},
    )


def waits_of(handled):
    return handled.data.get(WAITS, [])


def drain(handled):
    async def gathered():
        await asyncio.gather(*waits_of(handled), return_exceptions=True)

    asyncio.run(gathered())


def training(options, **extra):  # noqa: F811
    options.update(LONG_RUN, **extra)
    run = create()
    ticking(run, lambda current: current["step"] >= 2)
    return run


def test_a_generation_on_another_machine_waits_for_nothing_and_leaves_the_run_alone(engines, options):  # noqa: F811
    run = training(options)
    given = context(REMOTE)

    handled = generation_hooks.on_before_start(given)

    assert handled is given and waits_of(handled) == []
    assert runs.find(run["id"])["state"] == runs.TRAINING
    assert gpu_guard.clear(datetime.now(UTC)) is True


def test_a_local_generation_waits_until_the_run_saved_and_left_the_card(engines, options):  # noqa: F811
    run = training(options)
    engine = engines[run["id"]].engine

    handled = generation_hooks.on_before_start(context())
    drain(handled)

    paused = runs.find(run["id"])
    kinds = [event["type"] for event in events_of(folder(run))]
    assert len(waits_of(handled)) == 1
    assert paused["state"] == runs.YIELDED
    assert not launcher.alive(engine)
    assert kinds[-2:] == [RELEASED, FINISHED] and of_type(events_of(folder(run)), FINISHED)[-1]["status"] == YIELDED
    assert [row["step"] for row in runs.checkpoints_of(run["id"])][-1] == paused["step"]


def test_the_paused_run_resumes_alone_once_the_card_stayed_free_for_the_delay_and_ends(engines, options, card):  # noqa: F811
    run = training(options, steps=30)
    drain(generation_hooks.on_before_start(context()))
    paused = runs.find(run["id"])
    freed = datetime.now(UTC)
    card.generating = True
    monitor.tick(freed)
    card.generating = False

    monitor.tick(freed + timedelta(seconds=29))
    still = runs.find(run["id"])["state"]
    monitor.tick(freed + timedelta(seconds=30))
    done = until_state(run, runs.SELECTING)

    assert (paused["state"], still) == (runs.YIELDED, runs.YIELDED)
    assert [event["resumed_step"] for event in of_type(events_of(folder(run)), STARTED)] == [None, paused["step"]]
    assert done["step"] == 30


def test_an_engine_that_keeps_the_card_is_killed_at_the_limit_and_the_generation_goes_on(engines, options):  # noqa: F811
    run = training(options, ignore_commands=True)
    engine = engines[run["id"]].engine

    asyncio.run(generation_hooks.hold(limit=0.4))

    ended = runs.find(run["id"])
    assert (ended["state"], ended["interrupted_by"]) == (runs.INTERRUPTED, runs.GENERATION)
    assert not launcher.alive(engine)


def test_the_limit_of_a_generation_first_server_is_a_minute():
    assert generation_hooks.YIELD_LIMIT == 60.0


def test_on_a_protected_run_server_the_generation_waits_for_the_end_of_the_run_which_is_never_asked_to_leave(
    engines, options, monkeypatch,  # noqa: F811
):
    store_settings(monkeypatch, PROTECTED)
    run = training(options, steps=40)

    drain(generation_hooks.on_before_start(context()))

    assert runs.find(run["id"])["state"] == runs.SELECTING
    assert [event["status"] for event in of_type(events_of(folder(run)), FINISHED)] == ["done"]
    assert of_type(events_of(folder(run)), STARTED)[0]["resumed_step"] is None and len(of_type(events_of(folder(run)), STARTED)) == 1


def test_a_protected_run_is_never_killed_for_a_generation_that_waited_to_the_limit(engines, options, monkeypatch):  # noqa: F811
    store_settings(monkeypatch, PROTECTED)
    run = training(options)
    engine = engines[run["id"]].engine

    asyncio.run(generation_hooks.hold(limit=0.3))

    assert runs.find(run["id"])["state"] == runs.TRAINING
    assert launcher.alive(engine)


def test_a_protected_run_may_make_a_generation_wait_as_long_as_the_longest_run(monkeypatch):
    store_settings(monkeypatch, {**PROTECTED, "max_run_hours": "2"})

    assert generation_hooks.limit_of(False) == 7200.0


def test_no_run_starts_while_a_generation_waits_nor_before_the_delay_after_it(trainers, card, monkeypatch):  # noqa: F811
    run = create()
    launched = []
    monkeypatch.setattr(monitor, "launch", lambda taken: launched.append(taken["id"]))
    seen = []

    async def generation():
        wait = asyncio.ensure_future(waits_of(generation_hooks.on_before_start(context()))[0])
        await asyncio.sleep(0)
        seen.append(gpu_guard.clear(datetime.now(UTC) + timedelta(hours=1)))
        await wait

    asyncio.run(generation())
    after = datetime.now(UTC)
    monitor.tick(after + timedelta(seconds=28))
    early = list(launched)
    monitor.tick(after + timedelta(seconds=31))

    assert seen == [False]
    assert (early, launched) == ([], [run["id"]])


def test_the_waits_other_handlers_left_are_kept(trainers, card):  # noqa: F811
    other = object()

    handled = generation_hooks.on_before_start(context(**{WAITS: [other]}))

    assert handled.data[WAITS][0] is other and len(handled.data[WAITS]) == 2
    handled.data[WAITS][1].close()


def test_a_failure_of_the_guard_is_logged_and_the_generation_goes_on(trainers, card, monkeypatch, caplog):  # noqa: F811
    def broken(backend_id):
        raise RuntimeError("guard bug")

    monkeypatch.setattr(gpu_guard, "is_local", broken)
    given = context()

    with caplog.at_level(logging.ERROR, logger=LOGGER):
        handled = generation_hooks.on_before_start(given)

    assert handled is given and waits_of(handled) == []
    assert [record.exc_info[0] for record in caplog.records if record.name == LOGGER] == [RuntimeError]


def test_a_wait_that_fails_is_logged_ends_and_frees_the_card_for_the_runs(trainers, card, monkeypatch, caplog):  # noqa: F811
    def broken(ask):
        raise RuntimeError("monitor bug")

    monkeypatch.setattr(monitor, "release", broken)

    with caplog.at_level(logging.ERROR, logger=LOGGER):
        asyncio.run(generation_hooks.hold())

    assert [record.exc_info[0] for record in caplog.records if record.name == LOGGER] == [RuntimeError]
    assert gpu_guard.HOLDS == 0


def test_a_generation_given_up_while_it_waits_frees_the_card_for_the_runs(engines, options, monkeypatch):  # noqa: F811
    store_settings(monkeypatch, PROTECTED)
    training(options)

    async def given_up():
        wait = asyncio.ensure_future(generation_hooks.hold(limit=30.0))
        await asyncio.sleep(0.3)
        held = gpu_guard.HOLDS
        wait.cancel()
        await asyncio.gather(wait, return_exceptions=True)
        return held, wait.cancelled()

    assert asyncio.run(given_up()) == (1, True)
    assert gpu_guard.HOLDS == 0
