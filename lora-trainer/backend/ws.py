import asyncio
import logging
import threading
from dataclasses import dataclass, field

from fastapi import WebSocket, WebSocketDisconnect
from src.plugin_api import hooks, identity

from . import PLUGIN_ID, access, monitor
from .routes_runs import CONFIG, event_view, run_view

LOGGER = logging.getLogger(f"plugins.{PLUGIN_ID}")
SOCKET_PATH = f"/ws/plugins/{PLUGIN_ID}"
REFUSED = 4001
REFUSED_REASON = "Authentication failed"
PING = "ping"
PONG = "pong"


@dataclass
class Listener:
    user_id: str
    admin: bool
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


def message(run, event=None):
    shown = None if event is None else event_view(event)
    if event is not None and shown is None:
        return None
    view = run_view(run)
    del view[CONFIG]
    return {"run": view, "event": shown}


class Hub:
    def __init__(self):
        self.listeners = {}
        self.lock = threading.Lock()

    def add(self, socket, user_id, admin):
        listener = Listener(user_id, admin)
        with self.lock:
            self.listeners[socket] = listener
            if self.deliver not in monitor.SUBSCRIBERS:
                monitor.subscribe(self.deliver)
        return listener

    def remove(self, socket):
        with self.lock:
            self.listeners.pop(socket, None)

    def targets(self, owner_id):
        with self.lock:
            return [(socket, listener) for socket, listener in self.listeners.items() if listener.admin or listener.user_id == owner_id]

    def deliver(self, run, event=None):
        try:
            targets = self.targets(run["owner_user_id"])
            sent = message(run, event) if targets else None
            if sent is not None:
                hooks.run_on_app_loop(self.send(targets, sent))
        except RuntimeError:
            return
        except Exception:
            LOGGER.exception("A run update could not be delivered to the sockets")

    async def send(self, targets, sent):
        for socket, listener in targets:
            try:
                async with listener.lock:
                    await socket.send_json(sent)
            except Exception:
                self.remove(socket)


HUB = Hub()


async def serve(websocket: WebSocket):
    user, error = await identity.authenticate_websocket(websocket)
    if user is None:
        await websocket.accept()
        await websocket.close(code=REFUSED, reason=error or REFUSED_REASON)
        return
    await websocket.accept()
    hub = HUB
    listener = hub.add(websocket, user.id, access.is_admin(user))
    try:
        while True:
            if await websocket.receive_text() == PING:
                async with listener.lock:
                    await websocket.send_text(PONG)
    except WebSocketDisconnect:
        return
    finally:
        hub.remove(websocket)
