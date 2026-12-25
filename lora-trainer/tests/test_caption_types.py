import pytest
from backend import caption_types, captions, dataset_items, datasets
from backend.recipes import CREATURE

from .dataset_support import OTHER, OWNER, make_user
from .test_captions import dataset, fill, owner, remote, storage, writer  # noqa: F401


def marks(dataset):  # noqa: F811
    return [caption_types.read(item) for item in dataset_items.list_for(owner(), dataset["id"])]


def change(dataset, recipe):  # noqa: F811
    return datasets.update(owner(), dataset["id"], recipe=recipe)


@pytest.fixture
def captioned(dataset, library):  # noqa: F811
    items = fill(dataset, library, 3)
    dataset_items.set_caption(owner(), items[0]["id"], "sitting on a chair")
    dataset_items.set_caption(owner(), items[1]["id"], "1girl, sitting", dataset_items.TAGS)
    return items


def test_changing_the_type_marks_the_captions_already_written_and_keeps_their_text(dataset, captioned):  # noqa: F811
    change(dataset, "creature")

    assert marks(dataset) == [{"prose": "character"}, {"tags": "character"}, {}]
    first, second, _ = dataset_items.list_for(owner(), dataset["id"])
    assert (first["caption"], dataset_items.caption_for(second, dataset_items.TAGS)) == ("sitting on a chair", "1girl, sitting")


def test_a_caption_remembers_the_type_it_was_written_for_through_several_changes(dataset, captioned):  # noqa: F811
    change(dataset, "creature")
    dataset_items.set_caption(owner(), captioned[2]["id"], "running in a meadow")
    change(dataset, "object")
    assert marks(dataset) == [{"prose": "character"}, {"tags": "character"}, {"prose": "creature"}]

    change(dataset, "character")
    assert marks(dataset) == [{}, {}, {"prose": "creature"}]


def test_a_change_that_leaves_the_type_as_it_is_marks_nothing(dataset, captioned):  # noqa: F811
    datasets.update(owner(), dataset["id"], name="Renamed", recipe="character")

    assert marks(dataset) == [{}, {}, {}]


def test_writing_a_caption_clears_the_mark_of_that_style_only(dataset, captioned):  # noqa: F811
    dataset_items.set_caption(owner(), captioned[0]["id"], "1girl", dataset_items.TAGS)
    change(dataset, "creature")

    dataset_items.set_caption(owner(), captioned[0]["id"], "lying on a sofa")

    assert marks(dataset)[0] == {"tags": "character"}


async def test_writing_again_replaces_the_marked_captions_only_with_the_instruction_of_the_new_type(writer, remote, dataset, captioned):  # noqa: F811
    change(dataset, "creature")
    dataset_items.set_caption(owner(), captioned[2]["id"], "typed for the animal")

    state = await captions.start(owner(), dataset["id"], rewrite=True)
    await captions.JOBS[dataset["id"]].task

    assert state["total"] == 1
    assert [call["instruction"] for call in writer.calls] == [CREATURE.caption_instruction]
    assert [item["caption"] or "" for item in dataset_items.list_for(owner(), dataset["id"])] == ["caption 1", "", "typed for the animal"]
    assert marks(dataset) == [{}, {"tags": "character"}, {}]


async def test_an_excluded_image_is_not_written_again(writer, remote, dataset, captioned):  # noqa: F811
    change(dataset, "creature")
    dataset_items.set_state(owner(), captioned[0]["id"], "excluded")

    assert (await captions.start(owner(), dataset["id"], rewrite=True))["total"] == 0


def test_keeping_the_captions_clears_every_mark_for_the_owner_only(writer, dataset, captioned):  # noqa: F811
    from backend.errors import NotFound

    change(dataset, "creature")
    with pytest.raises(NotFound):
        captions.keep(make_user(OTHER), dataset["id"])
    assert any(marks(dataset))

    captions.keep(make_user(OWNER), dataset["id"])

    assert marks(dataset) == [{}, {}, {}]
    assert dataset_items.list_for(owner(), dataset["id"])[0]["caption"] == "sitting on a chair"
