from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import PLUGIN_ID, PLUGIN_VERSION, gpu_guard
from backend.api import router
from backend.recipes import RECIPES
from engine.core_versions import FAMILIES
from src.plugin_api import AccountType, User, get_current_active_user

from .conftest import store_settings

STATUS_URL = f"/api/plugins/{PLUGIN_ID}/status"
VALIDATED = "0.4.0"
UNVALIDATED = "9.9.9"
TRAINERS = "group-trainers"
FORCE = "force_unvalidated_core"
ALLOWED_GROUP = "allowed_group"


def user(user_id, admin=False):
    return User(
        id=user_id,
        username=f"name-{user_id}",
        email=f"{user_id}@test.com",
        password_hash="hash",
        account_type=AccountType.ADMIN if admin else AccountType.USER,
    )


@pytest.fixture
def instance(monkeypatch):
    import src.plugin_api.groups

    rows = {}
    memberships = {}
    store_settings(monkeypatch, rows)
    monkeypatch.setattr(src.plugin_api.groups, "get_user_groups", lambda user_id: [{"id": group_id} for group_id in memberships.get(user_id, [])])
    card = SimpleNamespace(free_mib=11000)
    monkeypatch.setattr(gpu_guard, "free_mib", lambda: card.free_mib)
    return SimpleNamespace(settings=rows, memberships=memberships, card=card)


def status(core_version, caller):
    app = FastAPI(version=core_version)
    app.include_router(router)
    if caller is not None:
        app.dependency_overrides[get_current_active_user] = lambda: caller
    with TestClient(app) as client:
        return client.get(STATUS_URL)


def test_the_status_names_the_plugin_and_opens_training_on_a_validated_core(instance):
    response = status(VALIDATED, user("admin-1", admin=True))

    assert response.status_code == 200
    assert response.json() == {
        "success": True,
        "data": {
            "plugin": PLUGIN_ID,
            "version": PLUGIN_VERSION,
            "core_version": VALIDATED,
            "can_train": True,
            "training": {"available": True, "reason": "", "families": list(FAMILIES)},
            "recipes": [recipe.shown() for recipe in RECIPES.values()],
        },
    }


@pytest.mark.parametrize("forced", ["false", "true"])
def test_the_status_closes_training_on_a_server_without_a_graphics_card_and_says_so(instance, forced):
    instance.settings[FORCE] = forced
    instance.card.free_mib = None

    training = status(VALIDATED, user("admin-1", admin=True)).json()["data"]["training"]

    assert training == {"available": False, "reason": "This server has no graphics card that training can use.", "families": []}


def test_a_card_with_little_free_memory_still_leaves_training_available(instance):
    instance.card.free_mib = 1

    assert status(VALIDATED, user("admin-1", admin=True)).json()["data"]["training"]["available"] is True


def test_the_status_keeps_training_available_when_the_backends_cannot_be_listed(instance, monkeypatch):
    def broken():
        raise RuntimeError("no container")

    monkeypatch.setattr(gpu_guard, "free_mib", broken)

    assert status(VALIDATED, user("admin-1", admin=True)).json()["data"]["training"]["available"] is True


def test_the_status_gives_the_reason_when_the_core_version_was_not_validated(instance):
    training = status(UNVALIDATED, user("admin-1", admin=True)).json()["data"]["training"]

    assert training["available"] is False
    assert UNVALIDATED in training["reason"]
    assert training["families"] == []


def test_the_administrator_switch_opens_training_on_a_core_version_that_was_not_validated(instance):
    instance.settings[FORCE] = "true"

    data = status(UNVALIDATED, user("admin-1", admin=True)).json()["data"]

    assert data["core_version"] == UNVALIDATED
    assert data["training"] == {"available": True, "reason": "", "families": list(FAMILIES)}


def test_the_status_tells_a_regular_user_whether_they_may_train(instance):
    instance.settings[ALLOWED_GROUP] = TRAINERS
    instance.memberships["member-1"] = [TRAINERS]

    assert status(VALIDATED, user("member-1")).json()["data"]["can_train"] is True
    assert status(VALIDATED, user("outsider-1")).json()["data"]["can_train"] is False


def test_the_status_needs_a_signed_in_user(instance):
    assert status(VALIDATED, None).status_code in (401, 403)
