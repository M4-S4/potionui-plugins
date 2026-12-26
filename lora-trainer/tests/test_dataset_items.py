import json

import pytest
from backend import dataset_items, datasets
from backend.errors import Forbidden, Invalid, NotFound

from .conftest import ULID
from .dataset_support import ADMIN, OTHER, OWNER, make_user

MAX_ITEMS = 200
MAX_CAPTION = 2000
EXCLUDED = "excluded"


@pytest.fixture
def dataset(trainers):
    return datasets.create(make_user(OWNER), "Portraits", "character", "zxq", "woman")


def add(refs, user_id=OWNER, dataset=None):
    return dataset_items.add(make_user(user_id), dataset["id"], refs)


def refs_of(items):
    return [json.loads(item["media_ref"]) for item in items]


def listed(dataset, user_id=OWNER):
    return dataset_items.list_for(make_user(user_id), dataset["id"])


def test_added_images_are_listed_in_insertion_order(dataset, library):
    first = [library.image(OWNER, "b.png"), library.image(OWNER, "a.png")]
    second = [library.image(OWNER, "c.png")]

    result = add(first, dataset=dataset)
    add(second, dataset=dataset)

    assert refs_of(result["added"]) == first
    assert result["skipped"] == []
    assert refs_of(listed(dataset)) == first + second
    assert {(item["dataset_id"], item["state"], item["caption"]) for item in listed(dataset)} == {(dataset["id"], "active", "")}


def test_a_ref_is_stored_as_canonical_json(dataset, library):
    library.image(OWNER, "a.png")

    added = add([{"item_id": "a.png", "kind": "library"}], dataset=dataset)["added"]

    assert added[0]["media_ref"] == '{"item_id":"a.png","kind":"library"}'


def test_a_duplicate_ref_is_skipped(dataset, library):
    ref = library.image(OWNER, "a.png")
    other = library.image(OWNER, "b.png")
    add([ref], dataset=dataset)

    result = add([{"item_id": "a.png", "kind": "library"}, other, other], dataset=dataset)

    assert refs_of(result["added"]) == [other]
    assert result["skipped"] == [{"item_id": "a.png", "kind": "library"}, other]
    assert refs_of(listed(dataset)) == [ref, other]


def test_another_users_media_is_refused_and_nothing_is_added(dataset, library):
    mine = library.image(OWNER, "a.png")
    theirs = library.image(OTHER, "b.png")

    with pytest.raises(Invalid) as refused:
        add([mine, theirs], dataset=dataset)

    assert refused.value.code == "not_found"
    assert listed(dataset) == []


def test_a_malformed_ref_is_refused_with_the_code_of_the_core(dataset, library):
    with pytest.raises(Invalid) as refused:
        add([{"kind": "library", "item_id": "a.png", "path": "../x"}], dataset=dataset)

    assert refused.value.code == "invalid_ref"


def test_a_media_that_is_not_an_image_is_refused(dataset, library):
    image = library.image(OWNER, "a.png")
    clip = library.file(OWNER, "clip.mp4", b"video", "video")

    with pytest.raises(Invalid) as refused:
        add([image, clip], dataset=dataset)

    assert refused.value.code == "not_an_image"
    assert listed(dataset) == []


def test_an_image_the_core_types_in_capitals_as_for_the_generation_history_is_added(dataset, library):
    generated = library.file(OWNER, "0.png", b"image", "IMAGE")

    result = add([generated], dataset=dataset)

    assert refs_of(result["added"]) == [generated]


def test_a_video_typed_in_capitals_is_still_refused(dataset, library):
    clip = library.file(OWNER, "0.mp4", b"video", "VIDEO")

    with pytest.raises(Invalid) as refused:
        add([clip], dataset=dataset)

    assert refused.value.code == "not_an_image"


def many(library, start, count):
    return [library.file(OWNER, f"{number:04d}.png", b"image", "image") for number in range(start, start + count)]


def test_a_dataset_holds_at_most_two_hundred_items(dataset, library):
    add(many(library, 0, MAX_ITEMS - 1), dataset=dataset)

    with pytest.raises(Invalid) as refused:
        add(many(library, MAX_ITEMS - 1, 2), dataset=dataset)

    assert refused.value.code == "too_many_items"
    assert len(listed(dataset)) == MAX_ITEMS - 1
    assert len(add(many(library, MAX_ITEMS - 1, 1), dataset=dataset)["added"]) == 1
    assert len(listed(dataset)) == MAX_ITEMS


def test_skipped_duplicates_do_not_count_against_the_limit(dataset, library):
    refs = many(library, 0, MAX_ITEMS)
    add(refs, dataset=dataset)

    assert add(refs[:3], dataset=dataset) == {"added": [], "skipped": refs[:3]}


def test_another_user_can_neither_add_to_nor_list_a_dataset(dataset, library):
    ref = library.image(OTHER, "a.png")

    for action in (lambda: add([ref], OTHER, dataset=dataset), lambda: listed(dataset, OTHER)):
        with pytest.raises(NotFound) as refused:
            action()
        assert refused.value.code == "dataset_not_found"
    assert listed(dataset) == []


def test_an_admin_cannot_change_the_items_of_another_users_dataset(dataset, library):
    item = add([library.image(OWNER, "a.png")], dataset=dataset)["added"][0]
    admin = make_user(ADMIN, admin=True)
    actions = (
        lambda: dataset_items.add(admin, dataset["id"], [library.image(ADMIN, "b.png")]),
        lambda: dataset_items.set_caption(admin, item["id"], "changed"),
        lambda: dataset_items.set_state(admin, item["id"], "excluded"),
        lambda: dataset_items.remove(admin, item["id"]),
    )

    for action in actions:
        with pytest.raises(Forbidden) as refused:
            action()
        assert refused.value.code == "not_the_owner"
    assert listed(dataset) == [item]


def test_an_admin_lists_the_items_of_any_dataset(dataset, library):
    add([library.image(OWNER, "a.png")], dataset=dataset)

    assert len(dataset_items.list_for(make_user(ADMIN, admin=True), dataset["id"])) == 1


@pytest.fixture
def item(dataset, library):
    return add([library.image(OWNER, "a.png")], dataset=dataset)["added"][0]


def test_a_caption_is_stored_stripped(item):
    updated = dataset_items.set_caption(make_user(OWNER), item["id"], "  smiling, red scarf \n")

    assert updated["caption"] == "smiling, red scarf"
    assert updated["id"] == item["id"]


def test_a_caption_may_be_empty_or_two_thousand_characters_long(item):
    assert dataset_items.set_caption(make_user(OWNER), item["id"], "x" * MAX_CAPTION)["caption"] == "x" * MAX_CAPTION
    assert dataset_items.set_caption(make_user(OWNER), item["id"], "   ")["caption"] == ""


@pytest.mark.parametrize("caption", ["x" * (MAX_CAPTION + 1), None])
def test_a_caption_too_long_or_not_text_is_refused(item, dataset, caption):
    with pytest.raises(Invalid) as refused:
        dataset_items.set_caption(make_user(OWNER), item["id"], caption)

    assert refused.value.code == "invalid_caption"
    assert listed(dataset)[0]["caption"] == ""


def test_an_item_is_excluded_then_active_again(item, dataset):
    assert dataset_items.set_state(make_user(OWNER), item["id"], "excluded")["state"] == "excluded"
    assert listed(dataset)[0]["state"] == "excluded"
    assert dataset_items.set_state(make_user(OWNER), item["id"], "active")["state"] == "active"


def test_an_unknown_state_is_refused(item):
    with pytest.raises(Invalid) as refused:
        dataset_items.set_state(make_user(OWNER), item["id"], "deleted")

    assert refused.value.code == "invalid_state"


def test_an_item_is_removed(item, dataset, library):
    kept = add([library.image(OWNER, "b.png")], dataset=dataset)["added"][0]

    dataset_items.remove(make_user(OWNER), item["id"])

    assert [entry["id"] for entry in listed(dataset)] == [kept["id"]]


def test_another_user_cannot_touch_an_item(item, dataset):
    other = make_user(OTHER)
    for action in (
        lambda: dataset_items.set_caption(other, item["id"], "mine"),
        lambda: dataset_items.set_state(other, item["id"], "excluded"),
        lambda: dataset_items.remove(other, item["id"]),
    ):
        with pytest.raises(NotFound) as refused:
            action()
        assert refused.value.code == "item_not_found"
    assert listed(dataset) == [item]


def test_an_unknown_item_is_not_found_and_a_malformed_id_is_invalid(item):
    with pytest.raises(NotFound) as unknown:
        dataset_items.remove(make_user(OWNER), ULID)
    with pytest.raises(Invalid) as malformed:
        dataset_items.remove(make_user(OWNER), "item")

    assert (unknown.value.code, malformed.value.code) == ("item_not_found", "invalid_id")


def test_the_dataset_list_counts_the_active_images_and_shows_the_first_as_the_cover(dataset, library):
    first, second = add([library.image(OWNER, "a.png"), library.image(OWNER, "b.png")], dataset=dataset)["added"]
    empty = datasets.create(make_user(OWNER), "Empty", "character", "zxq", "woman")

    def listed(field):
        return {entry["id"]: entry[field] for entry in datasets.list_for(make_user(OWNER))}

    def covers():
        return listed("cover")

    assert listed("images") == {dataset["id"]: 2, empty["id"]: 0}
    assert covers() == {dataset["id"]: json.loads(first["media_ref"]), empty["id"]: None}
    dataset_items.set_state(make_user(OWNER), first["id"], EXCLUDED)
    assert covers()[dataset["id"]] == json.loads(second["media_ref"])
    assert listed("images")[dataset["id"]] == 1
    dataset_items.set_state(make_user(OWNER), second["id"], EXCLUDED)
    assert covers()[dataset["id"]] is None


def stored_variants(dataset):
    return dataset_items.variants_of(listed(dataset)[0])


def test_variants_are_stored_stripped_without_blanks_or_repeats_in_their_order(item, dataset):
    updated = dataset_items.set_variants(make_user(OWNER), item["id"], [" sitting ", "", "walking", "sitting", "  "])

    assert dataset_items.variants_of(updated) == ["sitting", "walking"]
    assert stored_variants(dataset) == ["sitting", "walking"]


def test_an_item_has_no_variant_until_one_is_given_and_an_empty_list_clears_them(item, dataset):
    assert stored_variants(dataset) == []
    dataset_items.set_variants(make_user(OWNER), item["id"], ["sitting"])
    dataset_items.set_variants(make_user(OWNER), item["id"], [])

    assert stored_variants(dataset) == []


@pytest.mark.parametrize("variants", [
    ["a", "b", "c", "d"], ["x" * (MAX_CAPTION + 1)], "sitting", [3], None,
])
def test_more_than_three_variants_a_variant_too_long_or_not_a_list_of_texts_is_refused(item, dataset, variants):
    dataset_items.set_variants(make_user(OWNER), item["id"], ["kept"])
    with pytest.raises(Invalid) as refused:
        dataset_items.set_variants(make_user(OWNER), item["id"], variants)

    assert refused.value.code == "invalid_variants"
    assert stored_variants(dataset) == ["kept"]


def test_another_user_cannot_set_the_variants_of_an_item(item, dataset):
    with pytest.raises(NotFound):
        dataset_items.set_variants(make_user(OTHER), item["id"], ["mine"])
    assert stored_variants(dataset) == []


def test_a_caption_of_another_style_is_kept_apart_from_the_prose_caption(item):
    owner = make_user(OWNER)
    dataset_items.set_caption(owner, item["id"], "smiling in a park")

    updated = dataset_items.set_caption(owner, item["id"], "  1girl, smile, park ", style="tags")

    assert updated["caption"] == "smiling in a park"
    assert dataset_items.caption_for(updated, "tags") == "1girl, smile, park"
    assert dataset_items.caption_for(updated, "prose") == "smiling in a park"
    assert dataset_items.caption_for(updated, "json") == ""


def test_an_unknown_caption_style_is_refused(item):
    with pytest.raises(Invalid) as caught:
        dataset_items.set_caption(make_user(OWNER), item["id"], "text", style="haiku")

    assert caught.value.code == "invalid_caption_style"


def test_a_json_caption_is_stored_on_one_line_may_be_longer_and_must_hold_the_keys_the_model_reads(item):
    owner = make_user(OWNER)
    caption = {"high_level_description": "é" * 3000, "compositional_deconstruction": {"elements": []}}

    updated = dataset_items.set_caption(owner, item["id"], json.dumps(caption, indent=2, ensure_ascii=False), style="json")

    assert dataset_items.caption_for(updated, "json") == json.dumps(caption, ensure_ascii=False)
    for text in ("a smile", '{"high_level_description": "a smile"}', "[]"):
        with pytest.raises(Invalid) as caught:
            dataset_items.set_caption(owner, item["id"], text, style="json")
        assert caught.value.code == "invalid_json_caption"
    assert dataset_items.caption_for(dataset_items.set_caption(owner, item["id"], " ", style="json"), "json") == ""
