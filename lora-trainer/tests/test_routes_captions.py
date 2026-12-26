import asyncio

import httpx
import pytest
from fastapi import FastAPI

from backend import PLUGIN_ID, captions, dataset_items, datasets
from backend.api import router
from src.plugin_api import get_current_active_user

from .dataset_support import ADMIN, OTHER, OWNER, make_user
from .test_captions import BLIND, fill, remote, storage, stored, writer  # noqa: F401

BASE = f"http://test/api/plugins/{PLUGIN_ID}"
IDLE = {"state": "idle", "style": "prose", "total": 0, "done": 0, "failed": 0, "error": None}


@pytest.fixture
def dataset(trainers):
    return datasets.create(make_user(OWNER), "Portraits", "character", "zxq", "woman")


@pytest.fixture
def site(writer, remote):  # noqa: F811
    app = FastAPI()
    app.include_router(router)

    def client(user_id=OWNER):
        if user_id is None:
            app.dependency_overrides.pop(get_current_active_user, None)
        else:
            app.dependency_overrides[get_current_active_user] = lambda: make_user(user_id, admin=user_id == ADMIN)
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app))

    return client


def captions_url(dataset):
    return f"{BASE}/datasets/{dataset['id']}/captions"


def refused(response, status, code):
    assert response.status_code == status, response.text
    detail = response.json()["detail"]
    assert detail["success"] is False and detail["error"] == code and detail["message"]
    return detail


async def test_the_writer_route_tells_whether_captions_can_be_written(site, writer):  # noqa: F811
    async with site() as client:
        assert (await client.get(f"{BASE}/captions/writer")).json() == {"success": True, "data": {"available": True, "message": "", "name": "Seer"}}
        writer.status = BLIND
        answer = (await client.get(f"{BASE}/captions/writer")).json()["data"]

    assert answer["available"] is False
    assert answer["message"] == captions.NO_VISION_MESSAGE


async def test_before_any_start_the_state_is_idle_and_comes_with_the_typing_template(site, dataset):
    async with site() as client:
        answer = (await client.get(captions_url(dataset))).json()

    assert answer == {"success": True, "data": {**IDLE, "template": "zxq woman, ", "styles": ["prose", "tags", "json"]}}


async def test_a_started_job_writes_the_captions_and_reports_its_progress(site, dataset, library):
    items = fill(dataset, library, 3)
    async with site() as client:
        started = (await client.post(captions_url(dataset))).json()["data"]
        await captions.JOBS[dataset["id"]].task
        finished = (await client.get(captions_url(dataset))).json()["data"]

    assert (started["state"], started["total"]) == ("running", 3)
    assert {key: finished[key] for key in IDLE} == {"state": "done", "style": "prose", "total": 3, "done": 3, "failed": 0, "error": None}
    assert stored(dataset) == {item["id"]: f"caption {number}" for number, item in enumerate(items, start=1)}


async def test_a_job_and_a_suggestion_follow_the_style_asked_and_an_unknown_one_is_refused(site, dataset, library):
    item = fill(dataset, library, 1)[0]
    async with site() as client:
        await client.post(captions_url(dataset), params={"style": "tags"})
        await captions.JOBS[dataset["id"]].task
        listed = (await client.get(f"{BASE}/datasets/{dataset['id']}/items")).json()["data"][0]
        suggested = (await client.post(f"{BASE}/items/{item['id']}/caption", params={"style": "tags"})).json()["data"]
        refused(await client.post(captions_url(dataset), params={"style": "haiku"}), 400, "invalid_caption_style")
        refused(await client.post(f"{BASE}/items/{item['id']}/caption", params={"style": "haiku"}), 400, "invalid_caption_style")

    assert (listed["caption"], listed["styled_captions"]) == ("", {"tags": "caption 1"})
    assert suggested == {"text": "caption 2", "full": "zxq woman, caption 2", "variants": []}


async def test_the_page_is_offered_each_style_read_by_a_family_once(site, dataset, monkeypatch):
    from engine import families

    monkeypatch.setattr(families, "FAMILIES", ("moss_image", "z_image", "anima"))
    async with site() as client:
        answer = (await client.get(captions_url(dataset))).json()

    assert answer["data"]["styles"] == ["prose", "tags"]


async def test_a_second_start_is_refused_and_a_cancel_stops_after_the_call_in_flight(site, dataset, library, writer):  # noqa: F811
    fill(dataset, library, 3)
    writer.gate = asyncio.Event()
    async with site() as client:
        await client.post(captions_url(dataset))
        await writer.entered.wait()
        refused(await client.post(captions_url(dataset)), 409, "captioning_running")
        cancelling = (await client.delete(captions_url(dataset))).json()["data"]
        writer.gate.set()
        await captions.JOBS[dataset["id"]].task
        cancelled = (await client.get(captions_url(dataset))).json()["data"]

    assert cancelling["state"] == "running"
    assert (cancelled["state"], cancelled["done"]) == ("cancelled", 1)
    assert sorted(stored(dataset).values()) == ["", "", "caption 1"]


async def test_a_start_without_a_vision_model_is_refused_with_the_message(site, dataset, library, writer):  # noqa: F811
    fill(dataset, library, 1)
    writer.status = BLIND
    async with site() as client:
        detail = refused(await client.post(captions_url(dataset)), 409, "captioning_unavailable")

    assert detail["message"] == captions.NO_VISION_MESSAGE
    assert writer.calls == []


async def test_only_the_owner_starts_a_job_and_an_admin_may_watch_it(site, dataset, library):
    fill(dataset, library, 1)
    async with site(OTHER) as client:
        refused(await client.post(captions_url(dataset)), 404, "dataset_not_found")
        refused(await client.get(captions_url(dataset)), 404, "dataset_not_found")
    async with site(ADMIN) as client:
        refused(await client.post(captions_url(dataset)), 403, "not_the_owner")
        refused(await client.delete(captions_url(dataset)), 403, "not_the_owner")
        assert (await client.get(captions_url(dataset))).json()["data"]["state"] == "idle"
    assert dataset["id"] not in captions.JOBS


async def test_a_caption_is_suggested_for_one_image_without_being_stored(site, dataset, library):
    item = fill(dataset, library, 1)[0]
    async with site() as client:
        answer = (await client.post(f"{BASE}/items/{item['id']}/caption")).json()

    assert answer == {"success": True, "data": {"text": "caption 1", "full": "zxq woman, caption 1", "variants": []}}
    assert stored(dataset) == {item["id"]: ""}


async def test_a_suggestion_brings_the_other_captions_of_the_reply_as_variants(site, dataset, library, writer):  # noqa: F811
    item = fill(dataset, library, 1)[0]
    writer.outcomes[1] = "standing.\n\nsitting."
    async with site() as client:
        answer = (await client.post(f"{BASE}/items/{item['id']}/caption")).json()

    assert answer["data"] == {"text": "standing.", "full": "zxq woman, standing.", "variants": ["sitting."]}


async def test_a_refusal_of_the_language_model_reaches_the_user_with_its_code(site, dataset, library, writer):  # noqa: F811
    from src.plugin_api.prompts import PromptWriteRefused

    item = fill(dataset, library, 1)[0]
    writer.outcomes[1] = PromptWriteRefused("vision_not_supported", "This model cannot look at images.")
    async with site() as client:
        detail = refused(await client.post(f"{BASE}/items/{item['id']}/caption"), 409, "vision_not_supported")
        refused(await client.post(f"{BASE}/items/{dataset['id']}/caption"), 404, "item_not_found")

    assert detail["message"] == "This model cannot look at images."


async def test_a_suggestion_for_another_users_image_is_not_found_and_an_admin_is_refused(site, dataset, library, writer):  # noqa: F811
    item = fill(dataset, library, 1)[0]
    async with site(OTHER) as client:
        refused(await client.post(f"{BASE}/items/{item['id']}/caption"), 404, "item_not_found")
    async with site(ADMIN) as client:
        refused(await client.post(f"{BASE}/items/{item['id']}/caption"), 403, "not_the_owner")

    assert writer.calls == []
    assert dataset_items.list_for(make_user(OWNER), dataset["id"])[0]["caption"] == ""


async def test_every_caption_route_needs_a_signed_in_user(site, dataset):
    async with site(None) as client:
        assert (await client.get(f"{BASE}/captions/writer")).status_code in (401, 403)
        assert (await client.post(captions_url(dataset))).status_code in (401, 403)


async def test_the_captions_of_another_type_are_shown_then_written_again_or_kept(site, dataset, library):
    items = fill(dataset, library, 2)
    owner = make_user(OWNER)
    dataset_items.set_caption(owner, items[0]["id"], "typed")
    datasets.update(owner, dataset["id"], recipe="creature")
    items_url = f"{BASE}/datasets/{dataset['id']}/items"

    async with site() as client:
        assert [item["captioned_for"] for item in (await client.get(items_url)).json()["data"]] == [{"prose": "character"}, {}]
        started = (await client.post(captions_url(dataset), params={"rewrite": True})).json()["data"]
        await captions.JOBS[dataset["id"]].task
        assert started["total"] == 1
        assert [item["captioned_for"] for item in (await client.get(items_url)).json()["data"]] == [{}, {}]

        datasets.update(owner, dataset["id"], recipe="object")
        kept = await client.post(f"{captions_url(dataset)}/keep")
        assert (kept.status_code, kept.json()["data"]["state"]) == (200, "done")
        assert [item["captioned_for"] for item in (await client.get(items_url)).json()["data"]] == [{}, {}]
    async with site(OTHER) as client:
        refused(await client.post(f"{captions_url(dataset)}/keep"), 404, "dataset_not_found")
