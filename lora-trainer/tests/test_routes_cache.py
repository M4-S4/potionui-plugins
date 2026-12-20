import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import PLUGIN_ID, paths, runs
from backend.api import router
from src.plugin_api import get_current_active_user

from .dataset_support import ADMIN, OWNER, make_user
from .run_support import at

CACHE = f"/api/plugins/{PLUGIN_ID}/cache"
TEXT_BYTES = 300
LATENT_BYTES = 700


@pytest.fixture
def site(trainers):
    app = FastAPI()
    app.include_router(router)

    def client(user_id=ADMIN):
        app.dependency_overrides[get_current_active_user] = lambda: make_user(user_id, admin=user_id == ADMIN)
        return TestClient(app)

    return client


def filled():
    for kind, size in (("text", TEXT_BYTES), ("latents", LATENT_BYTES)):
        folder = paths.roots().cache / kind
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "entry.safetensors").write_bytes(b"c" * size)


def data(response):
    assert response.status_code == 200, response.text
    return response.json()["data"]


def refused(response, status, code):
    assert response.status_code == status, response.text
    assert response.json()["detail"]["error"] == code


def test_an_admin_reads_the_size_of_the_shared_cache_and_zero_before_any_run(site):
    assert data(site().get(CACHE)) == {"bytes": 0}
    filled()

    assert data(site().get(CACHE)) == {"bytes": TEXT_BYTES + LATENT_BYTES}


def test_clearing_the_cache_frees_every_entry_and_tells_how_much(site):
    filled()

    assert data(site().post(f"{CACHE}/clear")) == {"bytes": TEXT_BYTES + LATENT_BYTES}
    assert not paths.roots().cache.exists()
    assert data(site().get(CACHE)) == {"bytes": 0}
    assert data(site().post(f"{CACHE}/clear")) == {"bytes": 0}


def test_a_user_who_is_not_an_admin_can_neither_read_nor_clear_the_cache(site):
    filled()

    refused(site(OWNER).get(CACHE), 403, "admins_only")
    refused(site(OWNER).post(f"{CACHE}/clear"), 403, "admins_only")
    assert data(site().get(CACHE)) == {"bytes": TEXT_BYTES + LATENT_BYTES}


@pytest.mark.parametrize("state", runs.ACTIVE)
def test_the_cache_is_kept_while_a_run_holds_the_engine(site, state):
    filled()
    at(state)

    refused(site().post(f"{CACHE}/clear"), 409, "run_active")
    assert data(site().get(CACHE)) == {"bytes": TEXT_BYTES + LATENT_BYTES}


@pytest.mark.parametrize("state", (runs.QUEUED, runs.INTERRUPTED, runs.SELECTING, runs.DONE))
def test_a_run_waiting_or_finished_does_not_hold_the_cache(site, state):
    filled()
    at(state)

    assert data(site().post(f"{CACHE}/clear")) == {"bytes": TEXT_BYTES + LATENT_BYTES}
