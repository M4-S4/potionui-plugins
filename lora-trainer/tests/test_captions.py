import asyncio
import json
import os
from pathlib import Path

import pytest
from backend import PLUGIN_ID, captions, dataset_items, dataset_versions, datasets, paths
from backend.errors import Conflict, Forbidden, Invalid
from backend.recipes import CHARACTER
from engine.config import Buckets, Dataset
from engine.data import read_dataset
from PIL import Image

from .dataset_support import ADMIN, OWNER, make_user

LIMIT = 5 * 1024 * 1024
VISION = {"available": True, "vision": True, "name": "Seer", "code": None, "message": None, "models": []}
BLIND = {"available": True, "vision": False, "name": "Blind", "code": None, "message": None, "models": []}
NO_LLM = {"available": False, "vision": False, "name": None, "code": "no_llm", "message": "Ask an admin for a model.", "models": []}


class Writer:
    def __init__(self, storage):
        self.storage = storage
        self.status = VISION
        self.calls = []
        self.outcomes = {}
        self.hooks = {}
        self.gate = None
        self.entered = asyncio.Event()

    def writer_status(self, user_id, llm_id=None):
        return self.status

    async def write(self, user_id, instruction, **options):
        files = [self.storage / entry["value"] for entry in options["media"]]
        number = len(self.calls) + 1
        self.calls.append(
            {"user_id": user_id, "instruction": instruction, "options": options, "files": files, "sizes": [path.stat().st_size for path in files]}
        )
        self.entered.set()
        if self.gate is not None:
            await self.gate.wait()
        self.hooks.get(number, lambda: None)()
        outcome = self.outcomes.get(number, f"caption {number}")
        if isinstance(outcome, BaseException):
            raise outcome
        return {"text": outcome, "reasoning": None, "model_id": None, "llm_id": "llm-1"}


@pytest.fixture
def storage(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "storage_dir", lambda: tmp_path)
    return tmp_path


@pytest.fixture
def writer(storage, monkeypatch):
    from src.plugin_api import prompts

    stand_in = Writer(storage)
    monkeypatch.setattr(prompts, "prompt_writer_status", stand_in.writer_status)
    monkeypatch.setattr(prompts, "write_prompt_for_preset", stand_in.write)
    monkeypatch.setattr(captions, "JOBS", {})
    return stand_in


@pytest.fixture
def remote(library, monkeypatch):
    from src.plugin_api import media

    names = set()

    def local_path(user, ref):
        library.resolve(user, ref)
        return None if ref["item_id"] in names else library.entries[ref["item_id"]][1]

    monkeypatch.setattr(media, "media_local_path", local_path)
    return names


@pytest.fixture
def dataset(trainers):
    return datasets.create(make_user(OWNER), "Portraits", "character", "zxq", "woman")


def owner():
    return make_user(OWNER)


def fill(dataset, library, count):
    refs = [library.image(OWNER, f"{number:02d}.png") for number in range(count)]
    return dataset_items.add(owner(), dataset["id"], refs)["added"]


def stored(dataset):
    return {item["id"]: item["caption"] for item in dataset_items.list_for(owner(), dataset["id"])}


def tmp_files(storage):
    return [path for path in storage.rglob("*") if path.is_file() and "tmp" in path.relative_to(storage).parts]


def noise_png(library, name, side):
    library.directory.mkdir(parents=True, exist_ok=True)
    Image.frombytes("RGB", (side, side), os.urandom(side * side * 3)).save(library.directory / name, format="PNG")
    return library.register(OWNER, name, "image")


async def run(dataset):
    state = await captions.start(owner(), dataset["id"])
    await captions.JOBS[dataset["id"]].task
    return state


def test_a_vision_model_makes_captioning_available(writer):
    assert captions.writer_state(owner()) == {"available": True, "message": "", "name": "Seer"}


def test_a_model_without_vision_makes_captioning_unavailable_with_a_message(writer):
    writer.status = BLIND

    state = captions.writer_state(owner())

    assert state["available"] is False
    assert state["message"] == captions.NO_VISION_MESSAGE
    assert state["name"] is None


def test_no_model_at_all_gives_the_message_of_the_core(writer):
    writer.status = NO_LLM

    assert captions.writer_state(owner()) == {"available": False, "message": "Ask an admin for a model.", "name": None}


async def test_a_small_local_image_is_sent_as_it_is_with_the_recipe_instruction(writer, dataset, library, remote, storage):
    item = fill(dataset, library, 1)[0]

    text = await captions.caption_item(owner(), dataset, item)

    call = writer.calls[0]
    assert text == ["caption 1"]
    assert call["user_id"] == OWNER
    assert call["instruction"] == CHARACTER.caption_instruction
    assert call["options"] == {"media": [{"value": "library/00.png", "media_type": "image"}]}
    assert stored(dataset)[item["id"]] == ""
    assert tmp_files(storage) == []


async def test_a_tag_job_writes_one_line_of_tags_beside_the_prose_captions_and_leaves_the_variants_alone(writer, dataset, library, remote):
    first, second = fill(dataset, library, 2)
    dataset_items.set_caption(owner(), first["id"], "A smile in a park")
    dataset_items.set_variants(owner(), first["id"], ["Smiling outside"])
    dataset_items.set_caption(owner(), second["id"], "1girl, sitting", style="tags")
    writer.outcomes[1] = "1girl, smile,\n\npark, daylight"

    await captions.start(owner(), dataset["id"], "tags")
    await captions.JOBS[dataset["id"]].task

    items = dataset_items.list_for(owner(), dataset["id"])
    assert [call["instruction"] for call in writer.calls] == [CHARACTER.tag_instruction]
    assert [dataset_items.caption_for(item, "tags") for item in items] == ["1girl, smile, park, daylight", "1girl, sitting"]
    assert [item["caption"] for item in items] == ["A smile in a park", ""]
    assert dataset_items.variants_of(items[0]) == ["Smiling outside"]
    assert captions.state(owner(), dataset["id"])["style"] == "tags"


async def test_a_style_without_an_instruction_is_refused_before_any_call(writer, dataset, library, remote):
    fill(dataset, library, 1)

    with pytest.raises(Invalid) as caught:
        await captions.start(owner(), dataset["id"], "haiku")

    assert caught.value.code == "invalid_caption_style"
    assert writer.calls == [] and dataset["id"] not in captions.JOBS


async def test_an_eight_megabyte_image_is_sent_reduced_and_the_copy_is_deleted(writer, dataset, library, remote, storage):
    ref = noise_png(library, "big.png", 1700)
    item = dataset_items.add(owner(), dataset["id"], [ref])["added"][0]
    assert (library.directory / "big.png").stat().st_size > 8 * 1024 * 1024

    await captions.caption_item(owner(), dataset, item)

    sent = writer.calls[0]["files"][0]
    assert writer.calls[0]["sizes"][0] <= LIMIT
    assert sent.parent == paths.roots().datasets.parent / "tmp"
    assert not sent.exists()
    assert tmp_files(storage) == []


async def test_the_longest_side_is_stepped_down_until_the_copy_is_under_the_limit(writer, dataset, library, remote, monkeypatch):
    limit = 256 * 1024
    monkeypatch.setattr(captions, "MAX_IMAGE_BYTES", limit)
    ref = noise_png(library, "big.png", 600)
    item = dataset_items.add(owner(), dataset["id"], [ref])["added"][0]
    seen = []

    def measure():
        with Image.open(writer.calls[0]["files"][0]) as sent:
            seen.append(sent.size)

    writer.hooks[1] = measure

    await captions.caption_item(owner(), dataset, item)

    assert writer.calls[0]["sizes"][0] <= limit
    assert max(seen[0]) < 600


async def test_an_image_that_is_not_a_local_file_is_sent_as_a_copy_that_is_deleted(writer, dataset, library, remote, storage):
    item = fill(dataset, library, 1)[0]
    remote.add("00.png")

    await captions.caption_item(owner(), dataset, item)

    sent = writer.calls[0]["files"][0]
    assert sent.parent == paths.roots().datasets.parent / "tmp"
    assert writer.calls[0]["sizes"][0] == (library.directory / "00.png").stat().st_size
    assert tmp_files(storage) == []


async def test_a_copy_is_sent_when_the_storage_root_is_a_relative_folder(writer, dataset, library, remote, tmp_path, monkeypatch):
    item = fill(dataset, library, 1)[0]
    remote.add("00.png")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(paths, "storage_dir", lambda: Path("storage"))
    monkeypatch.setattr(paths, "_current", None)
    writer.storage = tmp_path / "storage"

    assert await captions.caption_item(owner(), dataset, item) == ["caption 1"]

    sent = writer.calls[0]["options"]["media"][0]["value"]
    assert sent.startswith(f"plugins/{PLUGIN_ID}/tmp/")
    assert tmp_files(tmp_path / "storage") == []


async def test_a_local_file_outside_the_storage_root_is_sent_as_a_copy(writer, dataset, library, remote, storage, monkeypatch):
    item = fill(dataset, library, 1)[0]
    monkeypatch.setattr(paths, "storage_dir", lambda: storage / "storage")
    writer.storage = storage / "storage"

    await captions.caption_item(owner(), dataset, item)

    assert writer.calls[0]["files"][0].parent == paths.roots().datasets.parent / "tmp"
    assert tmp_files(storage) == []


async def test_the_copy_is_deleted_when_the_call_fails(writer, dataset, library, remote, storage):
    item = fill(dataset, library, 1)[0]
    remote.add("00.png")
    writer.outcomes[1] = RuntimeError("down")

    with pytest.raises(RuntimeError):
        await captions.caption_item(owner(), dataset, item)

    assert writer.calls[0]["sizes"][0] > 0
    assert tmp_files(storage) == []


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("  standing\n in a   park,\tsmiling.  ", "standing in a park, smiling."),
        ("zxq woman, standing in a park.", "standing in a park."),
        ("ZXQ: standing in a park.", "standing in a park."),
        ("Woman, standing in a park.", "standing in a park."),
        ("Woman standing in a park.", "Woman standing in a park."),
        ("zxqa standing in a park.", "zxqa standing in a park."),
        ("x" * 2500, "x" * dataset_items.MAX_CAPTION),
    ],
)
async def test_a_returned_caption_is_cleaned(writer, dataset, library, remote, reply, expected):
    item = fill(dataset, library, 1)[0]
    writer.outcomes[1] = reply

    assert await captions.caption_item(owner(), dataset, item) == [expected]


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("standing.\n\nsitting.\n  \n  walking. ", ["standing.", "sitting.", "walking."]),
        ("1. standing.\n\n2) sitting.\n\n- walking.", ["standing.", "sitting.", "walking."]),
        ("standing.\n\nstanding.\n\n\n\nzxq woman,\n\nsitting.", ["standing.", "sitting."]),
        ("\n\n".join(f"pose {number}" for number in range(6)), [f"pose {number}" for number in range(4)]),
    ],
)
async def test_captions_separated_by_an_empty_line_come_back_cleaned_without_repeats_and_four_at_most(
    writer, dataset, library, remote, reply, expected,
):
    item = fill(dataset, library, 1)[0]
    writer.outcomes[1] = reply

    assert await captions.caption_item(owner(), dataset, item) == expected


async def test_the_job_stores_the_first_caption_and_keeps_the_others_as_variants(writer, dataset, library, remote):
    item = fill(dataset, library, 1)[0]
    writer.outcomes[1] = "standing.\n\nsitting.\n\nwalking."

    await run(dataset)

    (listed,) = dataset_items.list_for(owner(), dataset["id"])
    assert listed["caption"] == "standing."
    assert dataset_items.variants_of(listed) == ["sitting.", "walking."]


async def test_a_reply_that_holds_only_the_trigger_and_class_words_is_refused_as_empty(writer, dataset, library, remote):
    from src.plugin_api.prompts import PromptWriteRefused

    item = fill(dataset, library, 1)[0]
    writer.outcomes[1] = "zxq woman, "

    with pytest.raises(PromptWriteRefused) as refused:
        await captions.caption_item(owner(), dataset, item)

    assert refused.value.code == "empty_reply"


def test_the_state_is_idle_before_any_start(writer, dataset):
    assert captions.state(owner(), dataset["id"]) == {"state": "idle", "style": "prose", "total": 0, "done": 0, "failed": 0, "error": None}


async def test_the_job_captions_the_active_empty_items_in_order_and_keeps_typed_captions(writer, dataset, library, remote):
    items = fill(dataset, library, 4)
    dataset_items.set_caption(owner(), items[1]["id"], "typed by hand")
    dataset_items.set_state(owner(), items[2]["id"], "excluded")

    started = await run(dataset)

    assert started["state"] == "running"
    assert [call["files"][0].name for call in writer.calls] == ["00.png", "03.png"]
    assert stored(dataset) == {items[0]["id"]: "caption 1", items[1]["id"]: "typed by hand", items[2]["id"]: "", items[3]["id"]: "caption 2"}
    assert captions.state(owner(), dataset["id"]) == {"state": "done", "style": "prose", "total": 2, "done": 2, "failed": 0, "error": None}


async def test_cancel_after_three_then_start_again_writes_each_caption_once(writer, dataset, library, remote):
    items = fill(dataset, library, 10)
    writer.hooks[3] = lambda: captions.cancel(owner(), dataset["id"])

    await run(dataset)

    assert len(writer.calls) == 3
    assert captions.state(owner(), dataset["id"]) == {"state": "cancelled", "style": "prose", "total": 10, "done": 3, "failed": 0, "error": None}

    await run(dataset)

    names = [call["files"][0].name for call in writer.calls]
    assert len(writer.calls) == 10
    assert len(set(names)) == 10
    assert stored(dataset) == {item["id"]: f"caption {number}" for number, item in enumerate(items, start=1)}
    assert captions.state(owner(), dataset["id"]) == {"state": "done", "style": "prose", "total": 7, "done": 7, "failed": 0, "error": None}


async def test_a_second_start_while_running_is_refused(writer, dataset, library, remote):
    fill(dataset, library, 2)
    writer.gate = asyncio.Event()
    await captions.start(owner(), dataset["id"])
    await writer.entered.wait()

    with pytest.raises(Conflict) as refused:
        await captions.start(owner(), dataset["id"])

    assert refused.value.code == "captioning_running"
    assert captions.state(owner(), dataset["id"])["state"] == "running"
    writer.gate.set()
    await captions.JOBS[dataset["id"]].task
    assert len(writer.calls) == 2


async def test_a_start_without_a_vision_model_is_refused(writer, dataset, library, remote):
    fill(dataset, library, 1)
    writer.status = BLIND

    with pytest.raises(Conflict) as refused:
        await captions.start(owner(), dataset["id"])

    assert refused.value.code == "captioning_unavailable"
    assert refused.value.message == captions.NO_VISION_MESSAGE
    assert writer.calls == []


async def test_only_the_owner_starts_or_cancels_a_job(writer, dataset, library, remote):
    fill(dataset, library, 1)
    admin = make_user(ADMIN, admin=True)

    with pytest.raises(Forbidden):
        await captions.start(admin, dataset["id"])
    with pytest.raises(Forbidden):
        captions.cancel(admin, dataset["id"])

    assert writer.calls == []
    assert captions.state(admin, dataset["id"])["state"] == "idle"


async def test_an_item_captioned_by_hand_while_the_job_runs_is_not_overwritten(writer, dataset, library, remote):
    items = fill(dataset, library, 3)

    def by_hand():
        dataset_items.set_caption(owner(), items[0]["id"], "typed during the call")
        dataset_items.set_caption(owner(), items[1]["id"], "typed before its turn")

    writer.hooks[1] = by_hand

    await run(dataset)

    assert [call["files"][0].name for call in writer.calls] == ["00.png", "02.png"]
    assert stored(dataset) == {items[0]["id"]: "typed during the call", items[1]["id"]: "typed before its turn", items[2]["id"]: "caption 2"}
    assert captions.state(owner(), dataset["id"])["state"] == "done"


@pytest.mark.parametrize("code", ["media_unreadable", "media_unsupported", "empty_reply"])
async def test_a_refusal_about_one_file_counts_that_item_as_failed_and_goes_on(writer, dataset, library, remote, code):
    from src.plugin_api.prompts import PromptWriteRefused

    items = fill(dataset, library, 3)
    writer.outcomes[2] = PromptWriteRefused(code, "That file")

    await run(dataset)

    assert stored(dataset) == {items[0]["id"]: "caption 1", items[1]["id"]: "", items[2]["id"]: "caption 3"}
    assert captions.state(owner(), dataset["id"]) == {"state": "done", "style": "prose", "total": 3, "done": 2, "failed": 1, "error": None}


async def test_media_that_can_no_longer_be_read_counts_as_failed(writer, dataset, library, remote):
    items = fill(dataset, library, 2)
    library.delete({"kind": "library", "item_id": "00.png"})

    await run(dataset)

    assert stored(dataset) == {items[0]["id"]: "", items[1]["id"]: "caption 1"}
    assert captions.state(owner(), dataset["id"])["failed"] == 1


async def test_another_refusal_stops_the_job_as_failed_with_its_code(writer, dataset, library, remote):
    from src.plugin_api.prompts import PromptWriteRefused

    items = fill(dataset, library, 3)
    writer.outcomes[2] = PromptWriteRefused("llm_disabled", "The model is turned off.")

    await run(dataset)

    assert len(writer.calls) == 2
    assert stored(dataset)[items[2]["id"]] == ""
    assert captions.state(owner(), dataset["id"]) == {
        "state": "failed",
        "style": "prose",
        "total": 3,
        "done": 1,
        "failed": 0,
        "error": {"code": "llm_disabled", "message": "The model is turned off."},
    }


async def test_an_unexpected_error_stops_the_job_without_showing_its_text(writer, dataset, library, remote):
    fill(dataset, library, 2)
    writer.outcomes[1] = RuntimeError("secret internals")

    await run(dataset)

    state = captions.state(owner(), dataset["id"])
    assert state["state"] == "failed"
    assert state["error"]["code"] == "captioning_failed"
    assert "secret" not in state["error"]["message"]
    assert len(writer.calls) == 1


def test_the_template_and_the_full_caption_match_what_training_reads(dataset, library):
    item = fill(dataset, library, 1)[0]
    dataset_items.set_caption(owner(), item["id"], "standing in a park")
    version = dataset_versions.freeze(owner(), dataset["id"])
    folder = paths.version_dir(paths.roots(), dataset["id"], version["id"])
    engine_dataset = Dataset(version_dir=str(folder), trigger="zxq", class_word="woman", caption_dropout=0.0, flip=False)

    read = read_dataset(engine_dataset, Buckets(area=128, step=2, upscale=False))

    assert captions.template(dataset) == "zxq woman, "
    assert captions.full_caption(dataset, "standing in a park") == read[0].caption
    assert stored(dataset)[item["id"]] == "standing in a park"


JSON_CAPTION = {"high_level_description": "Smiling in a park.", "compositional_deconstruction": {"background": "a park", "elements": []}}


async def test_a_json_job_keeps_the_object_of_the_reply_on_one_line_without_the_words_training_adds(writer, dataset, library, remote):
    fill(dataset, library, 1)
    worded = {**JSON_CAPTION, "high_level_description": f"{dataset['trigger_word']} {dataset['class_word']}, Smiling in a park."}
    writer.outcomes[1] = f"```json\n{json.dumps(worded, indent=2)}\n```"

    await captions.start(owner(), dataset["id"], "json")
    await captions.JOBS[dataset["id"]].task

    [item] = dataset_items.list_for(owner(), dataset["id"])
    assert [call["instruction"] for call in writer.calls] == [CHARACTER.json_instruction]
    assert dataset_items.caption_for(item, "json") == json.dumps(JSON_CAPTION)
    assert item["caption"] == ""


@pytest.mark.parametrize("reply", ["A smile in a park", '{"high_level_description": "cut', '{"description": "other keys"}'])
async def test_a_json_job_counts_a_reply_that_is_no_json_caption_as_failed_and_goes_on(writer, dataset, library, remote, reply):
    fill(dataset, library, 2)
    writer.outcomes[1], writer.outcomes[2] = reply, json.dumps(JSON_CAPTION)

    await captions.start(owner(), dataset["id"], "json")
    await captions.JOBS[dataset["id"]].task

    assert [dataset_items.caption_for(item, "json") for item in dataset_items.list_for(owner(), dataset["id"])] == ["", json.dumps(JSON_CAPTION)]
    job = captions.state(owner(), dataset["id"])
    assert (job["state"], job["done"], job["failed"]) == ("done", 1, 1)
