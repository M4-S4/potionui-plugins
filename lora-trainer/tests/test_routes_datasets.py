import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import PLUGIN_ID
from backend.api import router
from src.plugin_api import get_current_active_user

from .conftest import ULID
from .dataset_support import ADMIN, OTHER, OUTSIDER, OWNER, make_user

BASE = f"/api/plugins/{PLUGIN_ID}"
DATASETS = f"{BASE}/datasets"
FIELDS = {"name": "Portraits", "recipe": "character", "trigger_word": "zxq", "class_word": "woman"}


@pytest.fixture
def site(trainers, library):
    app = FastAPI()
    app.include_router(router)

    def client(user_id=OWNER):
        if user_id is None:
            app.dependency_overrides.pop(get_current_active_user, None)
        else:
            app.dependency_overrides[get_current_active_user] = lambda: make_user(user_id, admin=user_id == ADMIN)
        return TestClient(app)

    return client


def created(site, user_id=OWNER, **changes):
    response = site(user_id).post(DATASETS, json={**FIELDS, **changes})
    assert response.status_code == 200, response.text
    return response.json()["data"]


def refused(response, status, code):
    assert response.status_code == status, response.text
    detail = response.json()["detail"]
    assert detail["success"] is False
    assert detail["error"] == code
    assert detail["message"]
    return detail


def test_a_trainer_creates_reads_and_lists_a_dataset(site):
    dataset = created(site)

    assert {key: dataset[key] for key in FIELDS} == FIELDS
    assert dataset["owner_user_id"] == OWNER
    assert site().get(f"{DATASETS}/{dataset['id']}").json() == {"success": True, "data": dataset}
    assert site().get(DATASETS).json() == {"success": True, "data": [{**dataset, "cover": None, "images": 0}]}


def test_a_user_who_may_not_train_is_refused_a_dataset(site):
    refused(site(OUTSIDER).post(DATASETS, json=FIELDS), 403, "training_not_allowed")


def test_an_invalid_field_is_refused_with_its_code(site):
    refused(site().post(DATASETS, json={**FIELDS, "trigger_word": "two words"}), 400, "invalid_trigger_word")
    assert site().post(DATASETS, json={"name": "Portraits"}).status_code == 422
    assert site().get(DATASETS).json()["data"] == []


def test_a_dataset_is_renamed_and_deleted_by_its_owner(site):
    dataset = created(site)
    url = f"{DATASETS}/{dataset['id']}"

    renamed = site().patch(url, json={"name": "Faces"}).json()["data"]
    assert renamed["name"] == "Faces"
    assert renamed["trigger_word"] == FIELDS["trigger_word"]

    assert site().delete(url).json() == {"success": True}
    refused(site().get(url), 404, "dataset_not_found")


def test_the_owner_changes_the_recipe_of_a_dataset(site):
    url = f"{DATASETS}/{created(site)['id']}"

    assert site().patch(url, json={"recipe": "object"}).json()["data"]["recipe"] == "object"
    refused(site().patch(url, json={"recipe": "landscape"}), 400, "invalid_recipe")


def test_another_user_cannot_reach_a_dataset_or_its_items(site, library):
    dataset = created(site)
    url = f"{DATASETS}/{dataset['id']}"

    for response in (
        site(OTHER).get(url),
        site(OTHER).patch(url, json={"name": "Mine"}),
        site(OTHER).delete(url),
        site(OTHER).get(f"{url}/items"),
        site(OTHER).post(f"{url}/items", json={"refs": [library.image(OTHER, "theirs.png")]}),
    ):
        refused(response, 404, "dataset_not_found")
    assert site(OTHER).get(DATASETS).json()["data"] == []


def test_an_admin_reads_any_dataset_but_cannot_change_it(site):
    dataset = created(site)
    url = f"{DATASETS}/{dataset['id']}"

    assert site(ADMIN).get(url).json()["data"] == dataset
    assert site(ADMIN).get(DATASETS).json()["data"] == [{**dataset, "cover": None, "images": 0}]
    refused(site(ADMIN).patch(url, json={"name": "Renamed"}), 403, "not_the_owner")


def test_an_unknown_dataset_is_not_found_and_a_malformed_id_is_invalid(site):
    refused(site().get(f"{DATASETS}/{ULID}"), 404, "dataset_not_found")
    refused(site().get(f"{DATASETS}/not-an-id"), 400, "invalid_id")


def test_images_are_added_listed_and_a_duplicate_is_skipped(site, library):
    dataset = created(site)
    url = f"{DATASETS}/{dataset['id']}/items"
    first, second = library.image(OWNER, "a.png"), library.image(OWNER, "b.png")

    answer = site().post(url, json={"refs": [first, second, first]}).json()["data"]

    assert [item["media_ref"] for item in answer["added"]] == [first, second]
    assert answer["skipped"] == [first]
    assert all(item["caption"] == "" and item["state"] == "active" for item in answer["added"])
    assert site().get(url).json() == {"success": True, "data": answer["added"]}


def test_the_media_of_another_user_and_a_file_that_is_not_an_image_are_refused(site, library):
    dataset = created(site)
    url = f"{DATASETS}/{dataset['id']}/items"

    refused(site().post(url, json={"refs": [library.image(OTHER, "theirs.png")]}), 400, "not_found")
    refused(site().post(url, json={"refs": [library.file(OWNER, "clip.mp4", b"video", "video")]}), 400, "not_an_image")
    assert site().post(url, json={"refs": "a.png"}).status_code == 422
    assert site().get(url).json()["data"] == []


def test_an_item_gets_a_caption_is_excluded_and_is_removed(site, library):
    dataset = created(site)
    items_url = f"{DATASETS}/{dataset['id']}/items"
    item = site().post(items_url, json={"refs": [library.image(OWNER, "a.png")]}).json()["data"]["added"][0]
    url = f"{BASE}/items/{item['id']}"

    captioned = site().patch(url, json={"caption": "  smiling in a park "}).json()["data"]
    assert captioned["caption"] == "smiling in a park"
    assert captioned["state"] == "active"

    varied = site().patch(url, json={"variants": [" sitting on a bench ", ""]}).json()["data"]
    assert varied["variants"] == ["sitting on a bench"]
    assert varied["caption"] == "smiling in a park"
    assert site().get(items_url).json()["data"][0]["variants"] == ["sitting on a bench"]
    refused(site().patch(url, json={"variants": ["a", "b", "c", "d"]}), 400, "invalid_variants")
    refused(site().patch(url, json={}), 400, "nothing_to_change")

    excluded = site().patch(url, json={"state": "excluded"}).json()["data"]
    assert excluded["state"] == "excluded"
    assert excluded["caption"] == "smiling in a park"

    refused(site().patch(url, json={"state": "archived"}), 400, "invalid_state")
    refused(site(OTHER).patch(url, json={"caption": "theirs"}), 404, "item_not_found")
    refused(site(ADMIN).delete(url), 403, "not_the_owner")

    assert site().delete(url).json() == {"success": True}
    assert site().get(items_url).json()["data"] == []
    refused(site().delete(url), 404, "item_not_found")


def test_an_item_keeps_one_caption_per_style_beside_its_prose_caption(site, library):
    dataset = created(site)
    items_url = f"{DATASETS}/{dataset['id']}/items"
    item = site().post(items_url, json={"refs": [library.image(OWNER, "a.png")]}).json()["data"]["added"][0]
    url = f"{BASE}/items/{item['id']}"
    site().patch(url, json={"caption": "smiling in a park"})

    tagged = site().patch(url, json={"caption": " smile, park ", "style": "tags"}).json()["data"]

    assert tagged["caption"] == "smiling in a park"
    assert tagged["styled_captions"] == {"tags": "smile, park"}
    assert site().get(items_url).json()["data"][0]["styled_captions"] == {"tags": "smile, park"}
    refused(site().patch(url, json={"caption": "x", "style": "haiku"}), 400, "invalid_caption_style")


def test_every_dataset_route_needs_a_signed_in_user(site):
    assert site(None).get(DATASETS).status_code in (401, 403)
    assert site(None).post(DATASETS, json=FIELDS).status_code in (401, 403)
