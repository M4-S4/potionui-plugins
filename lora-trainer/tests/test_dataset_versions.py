import hashlib
import json
import shutil
import sqlite3

import pytest
from backend import dataset_items, dataset_versions, datasets, paths
from backend.errors import Forbidden, Invalid, NotFound
from engine.config import Buckets, Dataset
from engine.data import read_dataset

from .conftest import ULID
from .dataset_support import ADMIN, OTHER, OWNER, make_user

TINY = Buckets(area=128, step=2, upscale=False)
GREEN = (0, 255, 0)
BLUE = (0, 0, 255)


@pytest.fixture
def dataset(trainers):
    return datasets.create(make_user(OWNER), "Portraits", "character", "zxq", "woman")


def fill(dataset, library, *images):
    refs = [library.image(OWNER, name, image_format, color=color) for name, image_format, color in images]
    items = dataset_items.add(make_user(OWNER), dataset["id"], refs)["added"]
    for item in items:
        dataset_items.set_caption(make_user(OWNER), item["id"], f"caption {item['id']}")
    return refs, items


def freeze(dataset, user_id=OWNER):
    return dataset_versions.freeze(make_user(user_id), dataset["id"])


def folder_of(version):
    return paths.version_dir(paths.roots(), version["dataset_id"], version["id"])


def versions_dir(dataset):
    return paths.dataset_dir(paths.roots(), dataset["id"]) / paths.VERSIONS_DIR


def read_json(version, name):
    return json.loads((folder_of(version) / name).read_text(encoding="utf-8"))


def stored_versions(db):
    with db.get_cursor() as cursor:
        cursor.execute("SELECT id FROM lora_trainer_dataset_versions")
        return [row["id"] for row in cursor.fetchall()]


@pytest.fixture
def three(dataset, library):
    return fill(dataset, library, ("a.png", "PNG", (255, 0, 0)), ("photo.png", "JPEG", GREEN), ("c.bin", "WEBP", BLUE))


def test_a_frozen_version_copies_the_active_items_in_order_with_their_real_format(dataset, library, three):
    refs, items = three
    excluded = fill(dataset, library, ("d.png", "PNG", BLUE))[1][0]
    dataset_items.set_state(make_user(OWNER), excluded["id"], "excluded")

    version = freeze(dataset)

    folder = folder_of(version)
    assert sorted(path.name for path in folder.iterdir()) == ["0001.png", "0002.jpg", "0003.webp", "captions.json", "manifest.json"]
    for name, ref in zip(["0001.png", "0002.jpg", "0003.webp"], refs):
        assert (folder / name).read_bytes() == library.entries[ref["item_id"]][1].read_bytes()
    assert read_json(version, "captions.json") == {
        "schema": 1,
        "items": [{"file": name, "caption": f"caption {item['id']}"} for name, item in zip(["0001.png", "0002.jpg", "0003.webp"], items)],
    }


def test_the_manifest_describes_the_version_without_paths_or_user_names(dataset, library, three, tmp_path):
    items = three[1]

    version = freeze(dataset)

    manifest = read_json(version, "manifest.json")
    folder = folder_of(version)
    assert manifest == {
        "schema": 1,
        "dataset_id": dataset["id"],
        "version_id": version["id"],
        "recipe": "character",
        "trigger_word": "zxq",
        "class_word": "woman",
        "created_at": version["created_at"],
        "fingerprint": version["fingerprint"],
        "items": [
            {
                "file": name,
                "sha256": hashlib.sha256((folder / name).read_bytes()).hexdigest(),
                "bytes": (folder / name).stat().st_size,
                "item_id": item["id"],
            }
            for name, item in zip(["0001.png", "0002.jpg", "0003.webp"], items)
        ],
    }
    for name in ("manifest.json", "captions.json"):
        text = (folder / name).read_text(encoding="utf-8")
        assert str(tmp_path) not in text
        assert OWNER not in text
        assert "uploads" not in text and "a.png" not in text


def test_a_version_is_stored_and_listed(dataset, three):
    version = freeze(dataset)

    assert version["dataset_id"] == dataset["id"]
    assert len(version["fingerprint"]) == 64
    assert dataset_versions.get(make_user(OWNER), version["id"]) == version
    assert dataset_versions.list_for(make_user(OWNER), dataset["id"]) == [version]
    assert dataset_versions.get(make_user(ADMIN, admin=True), version["id"]) == version


def test_an_admin_cannot_freeze_another_users_dataset(dataset, three):
    with pytest.raises(Forbidden) as refused:
        dataset_versions.freeze(make_user(ADMIN, admin=True), dataset["id"])

    assert refused.value.code == "not_the_owner"
    assert dataset_versions.list_for(make_user(OWNER), dataset["id"]) == []
    assert not versions_dir(dataset).exists() or list(versions_dir(dataset).iterdir()) == []


def test_freezing_again_with_nothing_changed_returns_the_same_version(dataset, three, trainers):
    version = freeze(dataset)

    again = freeze(dataset)

    assert again == version
    assert [path.name for path in versions_dir(dataset).iterdir()] == [version["id"]]
    assert stored_versions(trainers) == [version["id"]]


def test_freezing_again_after_the_folder_of_the_version_was_lost_makes_a_new_version(dataset, three):
    lost = freeze(dataset)
    shutil.rmtree(folder_of(lost))

    again = freeze(dataset)

    assert again["id"] != lost["id"]
    assert again["fingerprint"] == lost["fingerprint"]
    assert read_dataset(engine_dataset(again), TINY)


@pytest.mark.parametrize(
    "change",
    [
        lambda dataset, items: dataset_items.set_caption(make_user(OWNER), items[0]["id"], "another caption"),
        lambda dataset, items: dataset_items.set_state(make_user(OWNER), items[1]["id"], "excluded"),
        lambda dataset, items: dataset_items.set_variants(make_user(OWNER), items[0]["id"], ["another wording"]),
        lambda dataset, items: datasets.update(make_user(OWNER), dataset["id"], trigger_word="other"),
        lambda dataset, items: datasets.update(make_user(OWNER), dataset["id"], class_word="man"),
    ],
)
def test_a_change_of_caption_items_or_words_makes_a_new_version(dataset, three, change):
    first = freeze(dataset)
    change(dataset, three[1])

    second = freeze(dataset)

    assert second["id"] != first["id"]
    assert second["fingerprint"] != first["fingerprint"]
    assert folder_of(first).is_dir() and folder_of(second).is_dir()
    assert [version["id"] for version in dataset_versions.list_for(make_user(OWNER), dataset["id"])] == [first["id"], second["id"]]


def test_the_fingerprint_does_not_depend_on_the_dataset_name_or_ids(trainers, library):
    fingerprints = []
    for name in ("First", "Second"):
        dataset = datasets.create(make_user(OWNER), name, "character", "zxq", "woman")
        ref = library.image(OWNER, f"{name}.png", "PNG")
        item = dataset_items.add(make_user(OWNER), dataset["id"], [ref])["added"][0]
        dataset_items.set_caption(make_user(OWNER), item["id"], "same caption")
        fingerprints.append(freeze(dataset)["fingerprint"])

    assert fingerprints[0] == fingerprints[1]


def assert_nothing_left(dataset, db):
    assert stored_versions(db) == []
    folder = versions_dir(dataset)
    assert not folder.exists() or list(folder.iterdir()) == []


def test_a_dataset_without_an_active_item_is_not_frozen(dataset, library, trainers):
    with pytest.raises(Invalid) as empty:
        freeze(dataset)
    item = fill(dataset, library, ("a.png", "PNG", BLUE))[1][0]
    dataset_items.set_state(make_user(OWNER), item["id"], "excluded")
    with pytest.raises(Invalid) as excluded:
        freeze(dataset)

    assert (empty.value.code, excluded.value.code) == ("no_active_item", "no_active_item")
    assert_nothing_left(dataset, trainers)


def test_empty_captions_are_listed_and_nothing_is_frozen(dataset, library, three, trainers):
    items = three[1]
    for item in (items[0], items[2]):
        dataset_items.set_caption(make_user(OWNER), item["id"], "")

    with pytest.raises(Invalid) as refused:
        freeze(dataset)

    assert refused.value.code == "empty_caption"
    assert refused.value.items == (items[0]["id"], items[2]["id"])
    assert_nothing_left(dataset, trainers)


def test_media_that_can_no_longer_be_read_is_listed_and_nothing_is_frozen(dataset, library, three, trainers):
    refs, items = three
    library.delete(refs[1])

    with pytest.raises(Invalid) as refused:
        freeze(dataset)

    assert refused.value.code == "media_unavailable"
    assert refused.value.items == (items[1]["id"],)
    assert_nothing_left(dataset, trainers)


@pytest.mark.parametrize("image_format", ["GIF", "BMP"])
def test_an_image_format_outside_png_jpeg_webp_is_refused(dataset, library, three, trainers, image_format):
    odd = fill(dataset, library, ("odd.png", image_format, BLUE))[1][0]

    with pytest.raises(Invalid) as refused:
        freeze(dataset)

    assert refused.value.code == "unsupported_image"
    assert refused.value.items == (odd["id"],)
    assert_nothing_left(dataset, trainers)


def test_a_file_that_is_no_image_is_refused(dataset, library, trainers):
    ref = library.file(OWNER, "fake.png", b"not an image", "image")
    item = dataset_items.add(make_user(OWNER), dataset["id"], [ref])["added"][0]
    dataset_items.set_caption(make_user(OWNER), item["id"], "caption")

    with pytest.raises(Invalid) as refused:
        freeze(dataset)

    assert (refused.value.code, refused.value.items) == ("unsupported_image", (item["id"],))
    assert_nothing_left(dataset, trainers)


def test_a_failed_row_insert_leaves_no_folder(dataset, three, trainers, monkeypatch):
    with trainers.get_cursor() as cursor:
        cursor.execute("INSERT INTO lora_trainer_dataset_versions (id, dataset_id, fingerprint) VALUES (?, 'elsewhere', 'f')", (ULID,))
    monkeypatch.setattr(dataset_versions, "generate_ulid", lambda: ULID)

    with pytest.raises(sqlite3.IntegrityError):
        freeze(dataset)

    assert stored_versions(trainers) == [ULID]
    assert list(versions_dir(dataset).iterdir()) == []


def test_another_user_cannot_freeze_list_or_read_a_version(dataset, three):
    version = freeze(dataset)
    other = make_user(OTHER)

    for action, code in [
        (lambda: dataset_versions.freeze(other, dataset["id"]), "dataset_not_found"),
        (lambda: dataset_versions.list_for(other, dataset["id"]), "dataset_not_found"),
        (lambda: dataset_versions.get(other, version["id"]), "version_not_found"),
        (lambda: dataset_versions.get(make_user(OWNER), ULID), "version_not_found"),
    ]:
        with pytest.raises(NotFound) as refused:
            action()
        assert refused.value.code == code


def engine_dataset(version):
    return Dataset(version_dir=str(folder_of(version)), trigger="zxq", class_word="woman", caption_dropout=0.0, flip=False)


def test_the_engine_reads_a_frozen_version(dataset, three):
    items = three[1]

    version = freeze(dataset)

    read = read_dataset(engine_dataset(version), TINY)
    assert [(entry.file, entry.caption) for entry in read] == [
        (name, f"zxq woman, caption {item['id']}") for name, item in zip(["0001.png", "0002.jpg", "0003.webp"], items)
    ]
    assert [entry.sha256 for entry in read] == [entry["sha256"] for entry in read_json(version, "manifest.json")["items"]]


def test_deleting_the_original_media_after_the_freeze_changes_nothing_in_the_version(dataset, library, three):
    version = freeze(dataset)
    before = {path.name: path.read_bytes() for path in folder_of(version).iterdir()}
    for ref in three[0]:
        library.delete(ref)

    assert {path.name: path.read_bytes() for path in folder_of(version).iterdir()} == before
    assert len(read_dataset(engine_dataset(version), TINY)) == 3
    assert dataset_versions.get(make_user(OWNER), version["id"]) == version


def test_variants_go_into_the_captions_file_of_their_item_only_and_the_engine_reads_them(dataset, three):
    items = three[1]
    dataset_items.set_variants(make_user(OWNER), items[1]["id"], ["second wording", "third wording"])

    version = freeze(dataset)

    entries = read_json(version, "captions.json")["items"]
    assert [entry.get("variants") for entry in entries] == [None, ["second wording", "third wording"], None]
    read = read_dataset(engine_dataset(version), TINY)
    assert [entry.variants for entry in read] == [(), ("zxq woman, second wording", "zxq woman, third wording"), ()]


def test_a_version_without_variants_keeps_the_fingerprint_it_had_before_variants_existed(dataset, three):
    items = three[1]
    dataset_items.set_variants(make_user(OWNER), items[0]["id"], [])

    version = freeze(dataset)

    sums = [entry["sha256"] for entry in read_json(version, "manifest.json")["items"]]
    document = {
        "recipe": "character", "trigger_word": "zxq", "class_word": "woman",
        "items": [[digest, f"caption {item['id']}"] for digest, item in zip(sums, items)],
    }
    expected = hashlib.sha256(json.dumps(document, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    assert version["fingerprint"] == expected


def detector(monkeypatch, boxes_by_order):
    from src.plugin_api import media

    calls = []

    def detect(images, min_score=0.5):
        calls.append(list(images))
        return [list(boxes_by_order.get(index, [])) for index, _image in enumerate(images)]

    monkeypatch.setattr(media, "detect_faces", detect)
    return calls


def face(x, y, width, height):
    return {"x": x, "y": y, "width": width, "height": height, "score": 0.9, "landmarks": []}


def test_the_largest_face_of_each_image_goes_into_the_captions_file_as_a_box_in_image_fractions(dataset, three, monkeypatch):
    calls = detector(monkeypatch, {0: [face(1, 1, 2, 2), face(4, 8, 8, 4)], 2: [face(-4, 0, 8, 40)]})

    version = freeze(dataset)

    entries = read_json(version, "captions.json")["items"]
    sizes = [read_dataset(engine_dataset(version), TINY)[index] for index in (0, 2)]
    assert [len(found) for found in calls] == [3]
    assert entries[0]["face"] == [round(4 / sizes[0].width, 4), round(8 / sizes[0].height, 4), round(12 / sizes[0].width, 4), round(12 / sizes[0].height, 4)]
    assert "face" not in entries[1]
    assert entries[2]["face"] == [0.0, 0.0, round(4 / sizes[1].width, 4), 1.0]
    read = read_dataset(engine_dataset(version), TINY)
    assert read[0].face == tuple(entries[0]["face"])
    assert read[1].face is None


def test_found_faces_make_a_new_version_and_the_same_faces_again_reuse_it(dataset, three, monkeypatch):
    plain = freeze(dataset)
    detector(monkeypatch, {1: [face(2, 2, 6, 6)]})
    faced = freeze(dataset)
    assert faced["id"] != plain["id"]
    assert freeze(dataset)["id"] == faced["id"]


def test_without_a_face_detector_the_version_has_no_box_and_keeps_its_fingerprint(dataset, three, monkeypatch):
    from src.plugin_api import media

    def missing(images, min_score=0.5):
        raise FileNotFoundError("no detector")

    first = freeze(dataset)
    monkeypatch.setattr(media, "detect_faces", missing)
    again = freeze(dataset)
    assert again["id"] == first["id"]
    assert all("face" not in entry for entry in read_json(again, "captions.json")["items"])


def test_a_version_for_another_style_carries_the_captions_of_that_style_and_its_own_fingerprint(dataset, three):
    owner = make_user(OWNER)
    items = three[1]
    prose = freeze(dataset)
    with pytest.raises(Invalid) as caught:
        dataset_versions.freeze(owner, dataset["id"], style="tags")
    assert caught.value.code == "empty_caption"
    for index, item in enumerate(items):
        dataset_items.set_caption(owner, item["id"], f"tag{index}, smile", style="tags")
    dataset_items.set_variants(owner, items[0]["id"], ["the prose told in other words"])

    tagged = dataset_versions.freeze(owner, dataset["id"], style="tags")

    assert tagged["id"] != prose["id"] and tagged["fingerprint"] != prose["fingerprint"]
    assert [entry["caption"] for entry in read_json(tagged, "captions.json")["items"]] == ["tag0, smile", "tag1, smile", "tag2, smile"]
    assert read_json(tagged, "manifest.json")["caption_style"] == "tags"
    assert all("variants" not in entry for entry in read_json(tagged, "captions.json")["items"])
    assert "caption_style" not in read_json(prose, "manifest.json")
    dataset_items.set_variants(owner, items[0]["id"], [])
    assert freeze(dataset)["id"] == prose["id"]
    assert dataset_versions.freeze(owner, dataset["id"], style="tags")["id"] == tagged["id"]


@pytest.mark.parametrize("recipe", ["style", "object"])
def test_a_dataset_whose_recipe_is_not_about_a_face_is_frozen_without_looking_for_faces(trainers, library, monkeypatch, recipe):
    styled = datasets.create(make_user(OWNER), f"Set {recipe}", recipe, "zxq", "painting")
    fill(styled, library, ("a.png", "PNG", (255, 0, 0)), ("b.png", "PNG", GREEN))
    calls = detector(monkeypatch, {0: [face(1, 1, 2, 2)]})

    version = freeze(styled)

    assert calls == []
    assert all("face" not in entry for entry in read_json(version, "captions.json")["items"])
    assert read_json(version, "manifest.json")["recipe"] == recipe


@pytest.mark.parametrize("recipe", ["clothing", "pose"])
def test_the_faces_of_a_type_that_shows_people_are_frozen_for_the_weight_on_the_face(trainers, library, monkeypatch, recipe):
    worn = datasets.create(make_user(OWNER), f"Set {recipe}", recipe, "zxq", "jacket")
    fill(worn, library, ("a.png", "PNG", (255, 0, 0)), ("b.png", "PNG", GREEN))
    detector(monkeypatch, {0: [face(1, 1, 2, 2)]})

    entries = read_json(freeze(worn), "captions.json")["items"]

    assert ["face" in entry for entry in entries] == [True, False]
