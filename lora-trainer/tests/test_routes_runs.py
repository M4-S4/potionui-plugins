import json
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import PLUGIN_ID, base_models, estimates, monitor, paths, planning, runs
from backend.api import router
from backend.errors import Invalid
from engine.checkpoint import LORA_FILE
from engine.protocol import (
    CHECKPOINT, COUNT, ENCODING, ERROR, EVENTS_FILE, FINISHED, MEMORY, PHASE, PROGRESS, RELEASED, SAMPLE, STARTED, WARNING,
    EventWriter,
)
from src.plugin_api import get_current_active_user

from .conftest import ULID
from .dataset_support import ADMIN, OTHER, OWNER, make_user
from .run_support import CONFIG, at, create, walk

BASE = f"/api/plugins/{PLUGIN_ID}"
RUNS = f"{BASE}/runs"
MODELS = {"denoiser": "denoiser-1", "text_encoder": "encoder-1", "vae": "vae-1"}
PLAN = {"models": MODELS, "options": {"rank": 8}, "family": "moss_image", "start_from": None}
NEW_RUN = {**PLAN, "dataset_id": ULID}
PREFLIGHT = f"{BASE}/datasets/{ULID}/preflight"
FIRST_CHECKPOINT, SECOND_CHECKPOINT = (10, "checkpoints/step-10"), (20, "checkpoints/step-20")
FINDINGS = [{"code": "too_few_images", "message": "Add more images"}]
REPORT = {"ok": True, "findings": []}
VIEW_KEYS = {
    "id", "owner_user_id", "dataset_version_id", "base_model_id", "state", "step", "intent", "interrupted_by",
    "error_code", "error_message", "config", "created_at", "updated_at", "queued_at", "started_at", "finished_at",
    "chosen_checkpoint_id", "output_model_id", "start_after", "idle_minutes", "finished_step", "queue_position",
    "dataset_id",
}
CHECKPOINT_KEYS = {"id", "step", "path", "samples", "identity_score", "created_at"}
SECRET = "/srv/models/base.safetensors"


class Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, *args):
        self.calls.append(args)


@pytest.fixture
def published(monkeypatch):
    recorder = Recorder()
    monkeypatch.setattr(monitor, "publish", recorder)
    return recorder


@pytest.fixture
def stops(monkeypatch):
    recorder = Recorder()
    monkeypatch.setattr(monitor, "request_stop", recorder)
    return recorder


@pytest.fixture
def plans(monkeypatch):
    recorder = Recorder()

    def preflight(user, app, dataset_id, request):
        recorder(user.id, app, dataset_id, request)
        return REPORT

    def make(user, app, dataset_id, request, start=None):
        recorder(user.id, app, dataset_id, request, start)
        return create(user.id)

    monkeypatch.setattr(planning, "preflight", preflight)
    monkeypatch.setattr(planning, "create", make)
    return recorder


@pytest.fixture
def site(trainers, published, stops, catalogue):
    app = FastAPI()
    app.include_router(router)

    def client(user_id=OWNER):
        app.dependency_overrides[get_current_active_user] = lambda: make_user(user_id, admin=user_id == ADMIN)
        return TestClient(app)

    return client


def refused(response, status, code):
    assert response.status_code == status, response.text
    detail = response.json()["detail"]
    assert detail["success"] is False and detail["error"] == code and detail["message"]
    return detail


def data(response):
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["success"] is True
    return body["data"]


def write_events(run, events):
    folder = paths.run_folder(run["id"])
    folder.mkdir(parents=True, exist_ok=True)
    writer = EventWriter(folder)
    return [writer.emit(kind, **fields) for kind, fields in events]


def test_a_preflight_hands_the_body_to_planning_and_answers_its_report(site, plans):
    response = site().post(PREFLIGHT, json=PLAN)

    assert data(response) == REPORT
    assert [call[0] for call in plans.calls] == [OWNER]
    assert plans.calls[0][2:] == (ULID, PLAN)
    assert plans.calls[0][1] is not None


def test_a_preflight_without_options_or_family_hands_their_defaults_to_planning(site, plans):
    data(site().post(PREFLIGHT, json={"models": MODELS}))

    assert plans.calls[0][3] == {"models": MODELS, "options": {}, "family": None, "start_from": None}


def test_a_plan_with_a_base_model_alone_hands_only_that_model_to_planning(site, plans):
    data(site().post(PREFLIGHT, json={"models": {"denoiser": "whole-1"}}))

    assert plans.calls[0][-1]["models"] == {"denoiser": "whole-1"}


def test_a_failed_preflight_comes_through_with_its_findings(site, monkeypatch):
    def failing(user, app, dataset_id, request, start=None):
        raise Invalid("preflight_failed", "The dataset is not ready", items=FINDINGS)

    monkeypatch.setattr(planning, "preflight", failing)

    detail = refused(site().post(PREFLIGHT, json=PLAN), 400, "preflight_failed")
    assert detail["items"] == FINDINGS


def test_an_unknown_key_in_a_body_is_refused(site, plans):
    assert site().post(PREFLIGHT, json={**PLAN, "steps": 10}).status_code == 422
    assert site().post(RUNS, json={**NEW_RUN, "steps": 10}).status_code == 422
    assert site().post(RUNS, json={**NEW_RUN, "models": {**MODELS, "unet": "x"}}).status_code == 422
    assert plans.calls == []


def test_creating_a_run_hands_the_plan_to_planning_publishes_it_and_answers_its_view(site, plans, published):
    view = data(site().post(RUNS, json=NEW_RUN))

    assert set(view) == VIEW_KEYS
    assert (view["owner_user_id"], view["state"], view["config"], view["queue_position"]) == (OWNER, runs.QUEUED, CONFIG, 0)
    assert plans.calls[0][2:] == (ULID, PLAN, None)
    assert [call[0]["id"] for call in published.calls] == [view["id"]]


def test_a_delayed_start_reaches_planning_in_utc_and_a_time_without_zone_or_a_wrong_wait_is_refused(site, plans):
    data(site().post(RUNS, json={**NEW_RUN, "start": {"at": "2026-12-21T02:30:00+01:00", "idle_minutes": 15}}))

    assert plans.calls[0][4] == {"at": datetime(2026, 12, 21, 1, 30, tzinfo=UTC), "idle_minutes": 15}
    assert site().post(RUNS, json={**NEW_RUN, "start": {"at": "2026-12-21T02:30:00"}}).status_code == 422
    assert site().post(RUNS, json={**NEW_RUN, "start": {"idle_minutes": -1}}).status_code == 422
    assert site().post(RUNS, json={**NEW_RUN, "start": {"idle_minutes": 1441}}).status_code == 422


def test_a_refusal_of_planning_comes_through_and_publishes_nothing(site, monkeypatch, published):
    def failing(user, app, dataset_id, request, start=None):
        raise Invalid("preflight_failed", "The dataset is not ready", items=FINDINGS)

    monkeypatch.setattr(planning, "create", failing)

    detail = refused(site().post(RUNS, json=NEW_RUN), 400, "preflight_failed")
    assert detail["items"] == FINDINGS
    assert published.calls == []


def test_the_view_leaves_out_the_events_offset_and_the_model_hash(site):
    run = create()

    view = data(site().get(f"{RUNS}/{run['id']}"))

    assert "events_offset" not in view and "base_model_sha256" not in view
    assert {key: view[key] for key in VIEW_KEYS - {"queue_position", "dataset_id"}} == {key: run[key] for key in VIEW_KEYS - {"queue_position", "dataset_id"}}


def test_the_queue_position_is_given_to_queued_runs_only(site):
    first, second, running = create(), create(), at(runs.TRAINING)

    listed = {view["id"]: view["queue_position"] for view in data(site().get(RUNS))}

    assert listed == {first["id"]: 0, second["id"]: 1, running["id"]: None}


def test_a_user_lists_their_own_runs_newest_first_and_an_admin_lists_every_run(site):
    first, theirs, second = create(), create(OTHER), create()

    assert [view["id"] for view in data(site().get(RUNS))] == [second["id"], first["id"]]
    assert [view["id"] for view in data(site(OTHER).get(RUNS))] == [theirs["id"]]
    assert [view["id"] for view in data(site(ADMIN).get(RUNS))] == [second["id"], theirs["id"], first["id"]]


def test_a_run_is_read_with_its_checkpoints_by_its_owner_and_an_admin(site):
    run = create()
    runs.absorb(run["id"], events_offset=0, checkpoints=[SECOND_CHECKPOINT, FIRST_CHECKPOINT])

    for user_id in (OWNER, ADMIN):
        view = data(site(user_id).get(f"{RUNS}/{run['id']}"))
        assert set(view) == VIEW_KEYS | {"checkpoints", "base_model"}
        assert [set(checkpoint) for checkpoint in view["checkpoints"]] == [CHECKPOINT_KEYS] * 2
        assert [(checkpoint["step"], checkpoint["path"]) for checkpoint in view["checkpoints"]] == [FIRST_CHECKPOINT, SECOND_CHECKPOINT]


def test_another_user_cannot_reach_a_run(site, published, stops):
    run = at(runs.TRAINING)
    url = f"{RUNS}/{run['id']}"

    for response in (
        site(OTHER).get(url),
        site(OTHER).get(f"{url}/events"),
        site(OTHER).post(f"{url}/stop"),
        site(OTHER).post(f"{url}/cancel"),
        site(OTHER).post(f"{url}/resume"),
    ):
        refused(response, 404, "run_not_found")
    assert published.calls == [] and stops.calls == []


@pytest.mark.parametrize("action", ["stop", "cancel"])
def test_stopping_or_cancelling_a_running_run_signals_the_engine_and_publishes_once(site, published, stops, action):
    run = at(runs.TRAINING)

    view = data(site().post(f"{RUNS}/{run['id']}/{action}"))

    assert (view["state"], view["intent"]) == (runs.TRAINING, action)
    assert stops.calls == [(run["id"],)]
    assert [(call[0]["id"], call[0]["intent"]) for call in published.calls] == [(run["id"], action)]


@pytest.mark.parametrize(("action", "state", "expected"), [
    ("stop", runs.YIELDED, runs.INTERRUPTED),
    ("cancel", runs.QUEUED, runs.CANCELLED),
])
def test_a_stop_or_cancel_settled_at_once_does_not_signal_the_engine(site, published, stops, action, state, expected):
    run = at(state)

    view = data(site().post(f"{RUNS}/{run['id']}/{action}"))

    assert view["state"] == expected
    assert stops.calls == []
    assert [call[0]["state"] for call in published.calls] == [expected]


def test_an_admin_stops_the_run_of_another_user(site, stops):
    run = at(runs.TRAINING)

    assert data(site(ADMIN).post(f"{RUNS}/{run['id']}/stop"))["intent"] == runs.STOP
    assert stops.calls == [(run["id"],)]


def test_resuming_an_interrupted_run_queues_it_and_publishes_it(site, published, stops):
    run = at(runs.INTERRUPTED)

    view = data(site().post(f"{RUNS}/{run['id']}/resume"))

    assert (view["state"], view["queue_position"]) == (runs.QUEUED, 0)
    assert [call[0]["state"] for call in published.calls] == [runs.QUEUED]
    assert stops.calls == []


@pytest.mark.parametrize(("action", "state", "status", "code"), [
    ("stop", runs.QUEUED, 409, "run_not_running"),
    ("cancel", runs.EXPORTING, 409, "run_exporting"),
    ("cancel", runs.DONE, 409, "run_finished"),
    ("resume", runs.TRAINING, 409, "run_not_resumable"),
])
def test_a_refusal_of_the_runs_comes_through_with_its_status_and_publishes_nothing(site, published, action, state, status, code):
    run = at(state)

    refused(site().post(f"{RUNS}/{run['id']}/{action}"), status, code)
    assert published.calls == []


def test_an_unknown_run_is_not_found_and_a_malformed_id_is_invalid(site):
    refused(site().get(f"{RUNS}/{ULID}"), 404, "run_not_found")
    refused(site().get(f"{RUNS}/not-an-id"), 400, "invalid_id")


def test_the_events_of_a_run_come_filtered_with_the_offset_to_continue_from(site):
    run = create()
    written = write_events(run, [
        (STARTED, {"resumed_step": 0, "device": "cuda:0", "pid": 42}),
        (ERROR, {"class": "data", "message": SECRET, "details": {"path": SECRET}}),
    ])

    page = data(site().get(f"{RUNS}/{run['id']}/events"))

    assert page["events"] == [
        {"type": STARTED, "ts": written[0]["ts"], "resumed_step": 0, "device": "cuda:0"},
        {"type": ERROR, "ts": written[1]["ts"], "class": "data"},
    ]
    assert page["offset"] == (paths.run_folder(run["id"]) / EVENTS_FILE).stat().st_size
    assert data(site().get(f"{RUNS}/{run['id']}/events", params={"offset": page["offset"]})) == {
        "events": [], "offset": page["offset"],
    }


def test_a_run_without_an_events_file_has_no_events(site):
    assert data(site().get(f"{RUNS}/{create()['id']}/events")) == {"events": [], "offset": 0}


def test_paging_with_a_small_limit_gives_every_event_once(site):
    run = create()
    write_events(run, [(PROGRESS, {"step": step, "total": 7}) for step in range(7)])
    steps, offset, pages = [], 0, 0

    while True:
        page = data(site().get(f"{RUNS}/{run['id']}/events", params={"offset": offset, "limit": 3}))
        if not page["events"]:
            break
        steps += [event["step"] for event in page["events"]]
        offset, pages = page["offset"], pages + 1

    assert steps == list(range(7))
    assert pages == 3


def test_an_unknown_event_type_is_dropped_and_does_not_use_up_the_limit(site):
    run = create()
    folder = paths.run_folder(run["id"])
    folder.mkdir(parents=True)
    lines = [{"type": "mystery", "ts": "t0"}, {"type": RELEASED, "ts": "t1"}, {"type": RELEASED, "ts": "t2"}]
    (folder / EVENTS_FILE).write_text("".join(json.dumps(line) + "\n" for line in lines), encoding=ENCODING)

    page = data(site().get(f"{RUNS}/{run['id']}/events", params={"limit": 1}))

    assert page["events"] == [{"type": RELEASED, "ts": "t1"}]
    rest = data(site().get(f"{RUNS}/{run['id']}/events", params={"offset": page["offset"]}))
    assert rest["events"] == [{"type": RELEASED, "ts": "t2"}]


def test_an_events_file_that_cannot_be_read_is_a_conflict(site):
    run = create()
    folder = paths.run_folder(run["id"])
    folder.mkdir(parents=True)
    (folder / EVENTS_FILE).write_text("not json\n", encoding=ENCODING)

    detail = refused(site().get(f"{RUNS}/{run['id']}/events"), 409, "events_unreadable")
    assert str(folder) not in detail["message"]


@pytest.mark.parametrize("query", [{"limit": 0}, {"limit": 2001}, {"offset": -1}])
def test_an_out_of_range_page_is_refused(site, query):
    assert site().get(f"{RUNS}/{create()['id']}/events", params=query).status_code == 422


def test_every_event_type_keeps_only_its_shown_fields(site):
    run = create()
    extra = {"secret": SECRET}
    written = write_events(run, [
        (PHASE, {"phase": "training", **extra}),
        (COUNT, {"phase": "sampling", "done": 1, "total": 4, **extra}),
        (PROGRESS, {"step": 1, "total": 2, "loss": 0.5, "loss_ema": 0.4, "lr": 0.001, "it_s": 2.0,
                    "vram_peak_mb": 10, "vram_reserved_mb": 12, "eta_s": 3, **extra}),
        (SAMPLE, {"step": 1, "path": "samples/a.png", "prompt_index": 0, "seed": 7, **extra}),
        (CHECKPOINT, {"step": 1, "path": "checkpoints/step-1", **extra}),
        (RELEASED, extra),
        (WARNING, {"message": "careful", **extra}),
        (MEMORY, {"phase": "sampling", "step": 1, "allocated_mb": 8.0, "reserved_mb": 9.0, "peak_allocated_mb": 10.0,
                  "peak_reserved_mb": 11.0, "free_mb": 2.0, "total_mb": 12.0, **extra}),
        (FINISHED, {"status": "done", "step": 2, **extra}),
    ])

    events = data(site().get(f"{RUNS}/{run['id']}/events"))["events"]

    assert events == [{key: value for key, value in event.items() if key != "secret"} for event in written]


BASE_MODELS = f"{BASE}/base-models"
OFFERED = {"family": "moss_image", "models": [{"model_id": "denoiser-1", "format": "int8_convrot", "memory_preset": "moss-int8-12gb"}]}


@pytest.fixture
def offers(monkeypatch):
    recorder = Recorder()

    def offered(user, request):
        recorder(user.id, request)
        return OFFERED

    monkeypatch.setattr(base_models, "offered", offered)
    return recorder


def test_the_base_models_route_hands_the_asked_ids_to_planning_and_answers_its_list(site, offers):
    assert data(site().post(BASE_MODELS, json={"model_ids": ["denoiser-1", "other"], "family": "moss_image"})) == OFFERED
    assert data(site().post(BASE_MODELS, json={"model_ids": []})) == OFFERED

    assert data(site().post(BASE_MODELS, json={"model_ids": [], "text_encoder_ids": ["te-1"], "vae_ids": ["ae-1", "ae-2"]})) == OFFERED

    assert offers.calls == [
        (OWNER, {"model_ids": ["denoiser-1", "other"], "family": "moss_image", "text_encoder_ids": [], "vae_ids": []}),
        (OWNER, {"model_ids": [], "family": None, "text_encoder_ids": [], "vae_ids": []}),
        (OWNER, {"model_ids": [], "family": None, "text_encoder_ids": ["te-1"], "vae_ids": ["ae-1", "ae-2"]}),
    ]


@pytest.mark.parametrize("body", [
    {},
    {"model_ids": "denoiser-1"},
    {"model_ids": [3]},
    {"model_ids": [""]},
    {"model_ids": ["m"] * 1001},
    {"model_ids": ["denoiser-1"], "extra": True},
    {"model_ids": [], "text_encoder_ids": "te-1"},
    {"model_ids": [], "vae_ids": [""]},
    {"model_ids": [], "vae_ids": ["m"] * 501},
])
def test_the_base_models_route_refuses_a_body_that_is_not_a_bounded_list_of_ids(site, offers, body):
    assert site().post(BASE_MODELS, json=body).status_code == 422
    assert offers.calls == []


def test_the_base_models_route_takes_a_full_page_of_each_kind_of_base_model(site, offers):
    data(site().post(BASE_MODELS, json={"model_ids": ["m"] * 1000}))


STEERED = {
    "training": {"max_steps": 100}, "optimizer": {"name": "adamw", "lr": 0.0001},
    "checkpoints": {"every_steps": 50}, "samples": {"every_steps": 25},
}


@pytest.fixture
def commands(monkeypatch):
    recorder = Recorder()
    monkeypatch.setattr(monitor, "command", recorder)
    return recorder


def steered_at(state):
    return walk(create(config=STEERED), state)


def test_a_checkpoint_asked_on_a_running_run_reaches_the_engine(site, commands, published):
    run = steered_at(runs.TRAINING)

    view = data(site().post(f"{RUNS}/{run['id']}/checkpoint"))

    assert view["id"] == run["id"]
    assert commands.calls == [(run["id"], CHECKPOINT, None)]
    assert published.calls == []


@pytest.mark.parametrize(("body", "payload"), [
    ({}, {}),
    ({"prompt": None}, {}),
    ({"prompt": "zxq woman, laughing"}, {"prompt": "zxq woman, laughing"}),
])
def test_a_sample_asked_on_a_running_run_reaches_the_engine_with_its_prompt(site, commands, body, payload):
    run = steered_at(runs.TRAINING)

    data(site().post(f"{RUNS}/{run['id']}/sample", json=body))

    assert commands.calls == [(run["id"], SAMPLE, payload)]


@pytest.mark.parametrize("body", [{"prompt": "two\nlines"}, {"prompt": ""}, {"prompt": 4}])
def test_a_sample_with_a_wrong_prompt_is_refused_before_reaching_the_engine(site, commands, body):
    run = steered_at(runs.TRAINING)

    refused(site().post(f"{RUNS}/{run['id']}/sample", json=body), 400, "invalid_option")
    assert commands.calls == []


@pytest.mark.parametrize("action", ["checkpoint", "sample"])
def test_a_checkpoint_or_sample_on_a_run_that_is_not_running_is_refused(site, commands, action):
    run = steered_at(runs.INTERRUPTED)

    refused(site().post(f"{RUNS}/{run['id']}/{action}", json={}), 409, "run_not_running")
    assert commands.calls == []


def test_new_periods_of_a_running_run_are_stored_published_and_sent_to_the_engine(site, commands, published):
    run = steered_at(runs.TRAINING)

    view = data(site().post(f"{RUNS}/{run['id']}/periods", json={"sample_every": 10}))

    assert (view["config"]["checkpoints"], view["config"]["samples"]) == ({"every_steps": 50}, {"every_steps": 10})
    assert runs.find(run["id"])["config"] == view["config"]
    assert commands.calls == [(run["id"], "periods", {"checkpoint_every": 50, "sample_every": 10})]
    assert [call[0]["config"] for call in published.calls] == [view["config"]]


def test_new_periods_of_an_interrupted_run_are_stored_for_its_next_start_only(site, commands):
    run = steered_at(runs.INTERRUPTED)

    view = data(site().post(f"{RUNS}/{run['id']}/periods", json={"checkpoint_every": 20}))

    assert view["config"]["checkpoints"] == {"every_steps": 20}
    assert commands.calls == []


def test_periods_out_of_bounds_are_refused_and_change_nothing(site, commands, published):
    run = steered_at(runs.TRAINING)

    refused(site().post(f"{RUNS}/{run['id']}/periods", json={"checkpoint_every": 101}), 400, "invalid_option")
    assert runs.find(run["id"])["config"] == STEERED
    assert commands.calls == [] and published.calls == []


def test_a_resume_with_a_learning_rate_queues_the_run_with_it(site):
    run = steered_at(runs.INTERRUPTED)

    view = data(site().post(f"{RUNS}/{run['id']}/resume", json={"learning_rate": 0.0005}))

    assert (view["state"], view["config"]["optimizer"]) == (runs.QUEUED, {"name": "adamw", "lr": 0.0005})


@pytest.mark.parametrize("body", [None, {}, {"learning_rate": None}])
def test_a_resume_without_a_learning_rate_keeps_the_stored_one(site, body):
    run = steered_at(runs.INTERRUPTED)

    view = data(site().post(f"{RUNS}/{run['id']}/resume", json=body))

    assert (view["state"], view["config"]) == (runs.QUEUED, STEERED)


def test_a_resume_with_a_learning_rate_out_of_bounds_is_refused_and_leaves_the_run_interrupted(site):
    run = steered_at(runs.INTERRUPTED)

    refused(site().post(f"{RUNS}/{run['id']}/resume", json={"learning_rate": 1.0}), 400, "invalid_option")
    assert runs.find(run["id"]) == run


@pytest.mark.parametrize("action", ["checkpoint", "sample", "periods"])
def test_another_user_cannot_steer_a_run_through_the_routes(site, commands, action):
    run = steered_at(runs.TRAINING)

    refused(site(OTHER).post(f"{RUNS}/{run['id']}/{action}", json={}), 404, "run_not_found")
    assert commands.calls == []


def test_a_free_sample_event_keeps_its_prompt(site):
    run = create()
    written = write_events(run, [(SAMPLE, {"step": 2, "path": "samples/step-00000002-free-0.png", "prompt": "zxq", "seed": 1})])

    assert data(site().get(f"{RUNS}/{run['id']}/events"))["events"] == written


def stopped_with(saved):
    run = at(runs.TRAINING)
    runs.absorb(run["id"], events_offset=0, step=20, checkpoints=[FIRST_CHECKPOINT, SECOND_CHECKPOINT])
    for path in saved:
        folder = paths.run_folder(run["id"]) / path
        folder.mkdir(parents=True)
        (folder / LORA_FILE).write_bytes(b"lora")
    return runs.transition(run["id"], runs.INTERRUPTED, interrupted_by=runs.USER)


def test_finishing_a_stopped_run_leads_to_its_result_and_publishes_it_once(site, published, stops):
    run = stopped_with([FIRST_CHECKPOINT[1]])

    view = data(site().post(f"{RUNS}/{run['id']}/finish"))

    assert set(view) == VIEW_KEYS
    assert (view["state"], view["interrupted_by"]) == (runs.SELECTING, None)
    [(told,)] = published.calls
    assert (told["id"], told["state"]) == (run["id"], runs.SELECTING)
    assert stops.calls == []


def test_a_stopped_run_without_a_checkpoint_file_cannot_be_finished_and_stays_resumable(site, published):
    run = stopped_with([])

    refused(site().post(f"{RUNS}/{run['id']}/finish"), 409, "no_checkpoint")

    assert runs.find(run["id"]) == run
    assert published.calls == []


def test_the_presets_of_a_dataset_are_asked_for_a_family_and_its_memory_preset(site, monkeypatch):
    recorder = Recorder()
    monkeypatch.setattr(estimates, "presets_for", lambda user, *asked: recorder(user.id, *asked) or REPORT)
    url = f"{BASE}/datasets/{ULID}/presets"

    assert data(site().post(url, json={"family": "moss_image", "memory_preset": "moss-int8-12gb"})) == REPORT
    assert recorder.calls == [(OWNER, ULID, "moss_image", "moss-int8-12gb")]
    assert site().post(url, json={}).status_code == 422
