from types import SimpleNamespace

import pytest

from backend import gpu_guard

LOCAL = "local-backend"
REMOTE = "remote-backend"
SECOND = "second-local-backend"
INVALIDATE = "invalidate"
READ = "read"


class Card:
    def __init__(self):
        self.free_gb = 11.9
        self.generating = False
        self.leases = 0
        self.second_free_gb = None
        self.broken = False
        self.calls = []

    def list_backends(self):
        self.calls.append(READ)
        if self.broken:
            raise RuntimeError("no container")
        return [
            {"id": REMOTE, "execution_device": "remote", "vram_free_gb": None, "vram_total_gb": None},
            {"id": LOCAL, "execution_device": "this_host_gpu", "vram_free_gb": self.free_gb, "vram_total_gb": 12.0},
            {"id": SECOND, "execution_device": "this_host_gpu", "vram_free_gb": self.second_free_gb, "vram_total_gb": 12.0},
        ]

    def generation_active(self):
        return self.generating

    def invalidate(self):
        self.calls.append(INVALIDATE)

    def stats(self):
        return {"entries": 0, "active_leases": self.leases}


@pytest.fixture
def card(monkeypatch):
    from src.plugin_api import backends, generation, hooks

    fake = Card()
    lifecycle = SimpleNamespace(invalidate=fake.invalidate, stats=fake.stats)
    monkeypatch.setattr(backends, "list_backends", fake.list_backends)
    monkeypatch.setattr(generation, "generation_active", fake.generation_active)
    monkeypatch.setattr(hooks, "get_container", lambda: SimpleNamespace(model_lifecycle=lifecycle))
    monkeypatch.setattr(gpu_guard, "HOLDS", 0)
    monkeypatch.setattr(gpu_guard, "LAST_BUSY", None)
    return fake
