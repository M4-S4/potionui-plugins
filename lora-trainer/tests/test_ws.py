import importlib.util
import logging
import sys
import threading
from contextlib import ExitStack

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend import api, monitor, runs, ws
from engine.protocol import (
    CHECKPOINT, COUNT, ERROR, FINISHED, PHASE, PROGRESS, RELEASED, SAMPLE, STARTED, WARNING,
)
from src.plugin_api import hooks, identity

from .dataset_support import ADMIN, OTHER, OWNER, make_user
from .fixtures import wait_until
from .run_support import at

LOGGER = "plugins.lora-trainer"
TS = "2026-01-01T00:00:00.000Z"
SECRET = "/srv/models/base.safetensors"
REFUSAL = "Authentication required"
SHOWN = [
    ({"type": STARTED, "resumed_step": 4, "device": "cuda:0", "pid": 9}, {"resumed_step": 4, "device": "cuda:0"}),
    ({"type": PHASE, "phase": "training", "detail": SECRET}, {"phase": "training"}),
    ({"type": COUNT, "phase": "caching_text", "done": 2, "total": 5, "detail": SECRET}, {"phase": "caching_text", "done": 2, "total": 5}),
    (
        {"type": PROGRESS, "step": 1, "total": 2, "loss": 0.5, "loss_ema": 0.4, "lr": 0.001, "it_s": 2.0,
         "vram_peak_mb": 10, "vram_reserved_mb": 12, "eta_s": 3, "detail": SECRET},
        {"step": 1, "total": 2, "loss": 0.5, "loss_ema": 0.4, "lr": 0.001, "it_s": 2.0, "vram_peak_mb": 10,
         "vram_reserved_mb": 12, "eta_s": 3},
    ),
    ({"type": SAMPLE, "step": 1, "path": "samples/a.png", "prompt_index": 0, "seed": 7, "detail": SECRET},
     {"step": 1, "path": "samples/a.png", "prompt_index": 0, "seed": 7}),
    ({"type": CHECKPOINT, "step": 1, "path": "checkpoints/step-1", "detail": SECRET}, {"step": 1, "path": "checkpoints/step-1"}),
    ({"type": RELEASED, "detail": SECRET}, {}),
    ({"type": WARNING, "message": "careful", "detail": SECRET}, {"message": "careful"}),
    ({"type": ERROR, "class": "data", "message": SECRET, "detail": {"path": SECRET}}, {"class": "data"}),
    ({"type": FINISHED, "status": "done", "step": 2, "detail": SECRET}, {"status": "done", "step": 2}),
]


class BrokenSocket:
    def __init__(self):
        self.attempts = 0

    async def send_json(self, message):
        self.attempts += 1
        raise RuntimeError("gone")


@pytest.fixture(autouse=True)
def fresh_hub(monkeypatch):
    monkeypatch.setattr(monitor, "SUBSCRIBERS", [])
    monkeypatch.setattr(ws, "HUB", ws.Hub())


@pytest.fixture
def signed_in(monkeypatch):
    async def authenticate(websocket):
        user_id = websocket.query_params.get("user")
        return (make_user(user_id, admin=user_id == ADMIN), None) if user_id else (None, REFUSAL)

    monkeypatch.setattr(identity, "authenticate_websocket", authenticate)


def serve(monkeypatch, socket_router):
    app = FastAPI()
    app.include_router(socket_router)
    client = TestClient(app)
    client.__enter__()

    async def run(coro):
        await coro

    monkeypatch.setattr(hooks, "run_on_app_loop", lambda coro: client.portal.start_task_soon(run, coro))
    return client


@pytest.fixture
def client(signed_in, monkeypatch):
    with ExitStack() as stack:
        test_client = serve(monkeypatch, api.ws_router)
        stack.callback(test_client.__exit__, None, None, None)
        test_client.sockets = stack.enter_context(ExitStack())
        yield test_client


def connect(client, user_id):
    opened = client.sockets.enter_context(client.websocket_connect(f"{ws.SOCKET_PATH}?user={user_id}"))
    opened.send_text(ws.PING)
    assert opened.receive_text() == ws.PONG
    return opened


def publish_from_a_thread(run, event=None):
    worker = threading.Thread(target=monitor.publish, args=(run, event))
    worker.start()
    worker.join()


def event(kind, **fields):
    return {"type": kind, "ts": TS, **fields}


def test_a_refused_socket_is_closed_with_the_authentication_code(client):
    with client.websocket_connect(ws.SOCKET_PATH) as socket:
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_text()

    assert closed.value.code == 4001


def test_the_socket_answers_pong_to_ping(client):
    with client.websocket_connect(f"{ws.SOCKET_PATH}?user={OWNER}") as socket:
        socket.send_text(ws.PING)
        assert socket.receive_text() == ws.PONG


def test_the_owner_and_an_admin_receive_a_run_published_from_a_worker_thread_and_another_user_does_not(client, trainers):
    run = at(runs.TRAINING)
    theirs = at(runs.TRAINING, owner=OTHER)
    owner, admin, other = connect(client, OWNER), connect(client, ADMIN), connect(client, OTHER)

    publish_from_a_thread(run, event(PROGRESS, step=3, total=10, secret=SECRET))
    publish_from_a_thread(theirs)

    for socket in (owner, admin):
        message = socket.receive_json()
        assert message["event"] == event(PROGRESS, step=3, total=10)
        assert message["run"]["id"] == run["id"] and message["run"]["state"] == runs.TRAINING
    assert other.receive_json()["run"]["id"] == theirs["id"]
    assert admin.receive_json()["run"]["id"] == theirs["id"]


def test_the_run_of_a_message_is_the_run_view_without_its_config(client, trainers):
    run = at(runs.TRAINING)
    owner = connect(client, OWNER)

    publish_from_a_thread(run)

    message = owner.receive_json()
    assert message["event"] is None
    assert "config" not in message["run"] and "events_offset" not in message["run"] and "base_model_sha256" not in message["run"]
    assert message["run"]["queue_position"] is None


@pytest.mark.parametrize(("raw", "shown"), SHOWN)
def test_each_event_type_keeps_only_its_shown_fields(trainers, raw, shown):
    message = ws.message(at(runs.TRAINING), {**raw, "ts": TS})

    assert message["event"] == {"type": raw["type"], "ts": TS, **shown}


def test_an_event_of_an_unknown_type_sends_nothing(trainers):
    assert ws.message(at(runs.TRAINING), event("mystery", detail=SECRET)) is None


def test_a_socket_that_fails_on_send_is_dropped_and_the_others_still_get_the_message(client, trainers):
    run = at(runs.TRAINING)
    broken = BrokenSocket()
    ws.HUB.add(broken, OWNER, False)
    owner = connect(client, OWNER)

    publish_from_a_thread(run)
    assert owner.receive_json()["run"]["id"] == run["id"]
    publish_from_a_thread(run)
    assert owner.receive_json()["run"]["id"] == run["id"]

    assert broken.attempts == 1


def test_a_delivery_without_a_running_application_does_nothing_and_raises_nothing(trainers, monkeypatch, caplog):
    scheduled = []

    def no_loop(coro):
        scheduled.append(coro)
        coro.close()
        raise RuntimeError("Application event loop is closed")

    monkeypatch.setattr(hooks, "run_on_app_loop", no_loop)
    broken = BrokenSocket()
    ws.HUB.add(broken, OWNER, False)

    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        ws.HUB.deliver(at(runs.TRAINING), event(RELEASED))

    assert len(scheduled) == 1 and broken.attempts == 0
    assert [record for record in caplog.records if record.name == LOGGER] == []


def test_a_delivery_that_fails_for_another_reason_is_logged_and_raises_nothing(trainers, monkeypatch, caplog):
    def failing(coro):
        coro.close()
        raise ValueError("scheduler bug")

    monkeypatch.setattr(hooks, "run_on_app_loop", failing)
    ws.HUB.add(BrokenSocket(), OWNER, False)

    with caplog.at_level(logging.ERROR, logger=LOGGER):
        ws.HUB.deliver(at(runs.TRAINING), event(RELEASED))

    assert [record.exc_info[0] for record in caplog.records if record.name == LOGGER] == [ValueError]


def test_a_delivery_to_nobody_schedules_nothing(trainers, monkeypatch):
    scheduled = []
    monkeypatch.setattr(hooks, "run_on_app_loop", scheduled.append)
    ws.HUB.add(BrokenSocket(), OTHER, False)

    ws.HUB.deliver(at(runs.TRAINING), event(RELEASED))

    assert scheduled == []


def test_a_socket_that_disconnects_stops_receiving(client, trainers, monkeypatch):
    run = at(runs.TRAINING)
    with client.websocket_connect(f"{ws.SOCKET_PATH}?user={OWNER}") as socket:
        socket.send_text(ws.PING)
        assert socket.receive_text() == ws.PONG
        assert len(ws.HUB.listeners) == 1
    wait_until(lambda: not ws.HUB.listeners)
    scheduled = []
    monkeypatch.setattr(hooks, "run_on_app_loop", scheduled.append)

    for _ in range(100):
        ws.HUB.deliver(run, None)
        if not scheduled:
            break
        scheduled.pop().close()
        threading.Event().wait(0.02)

    assert scheduled == []


def test_no_message_is_delivered_twice_after_the_api_module_is_executed_again(signed_in, trainers, monkeypatch):
    monkeypatch.setitem(sys.modules, api.__name__, api)
    spec = importlib.util.spec_from_file_location(api.__name__, api.__file__)
    again = importlib.util.module_from_spec(spec)
    sys.modules[api.__name__] = again
    spec.loader.exec_module(again)
    with ExitStack() as stack:
        client = serve(monkeypatch, again.ws_router)
        stack.callback(client.__exit__, None, None, None)
        client.sockets = stack.enter_context(ExitStack())
        run = at(runs.TRAINING)
        first, second = connect(client, OWNER), connect(client, OWNER)

        publish_from_a_thread(run)

        for socket in (first, second):
            assert socket.receive_json()["run"]["id"] == run["id"]
            socket.send_text(ws.PING)
            assert socket.receive_text() == ws.PONG
