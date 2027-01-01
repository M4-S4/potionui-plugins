import json
from datetime import UTC, datetime, timedelta

import pytest

from backend import cards, dataset_items, datasets, estimates, gpu_guard, paths, runs
from backend.errors import Forbidden, Invalid
from engine.families import get
from engine.protocol import COUNT, EVENTS_FILE, PHASE, PROGRESS, SAMPLING, STARTED, TRAINING

from .dataset_support import OUTSIDER, OWNER, make_user
from .run_support import CONFIG, create, walk
from .weight_support import catalogue  # noqa: F401

MOSS = "moss_image"
KLEIN = "flux2_klein"
MOSS_PRESET = "moss-int8-12gb"
AREA = 1024**2
BEGIN = datetime(2026, 12, 23, tzinfo=UTC)
MOSS_STEP = 2 / (0.387 + 0.395)


def config(preset=MOSS_PRESET, extra=(), **training):
    return {
        **CONFIG, "family": MOSS, "memory_preset": {**CONFIG["memory_preset"], "id": preset},
        "buckets": {"area": AREA, **({"extra_areas": list(extra)} if extra else {})}, "training": training,
        "samples": {"profile": "faithful", "side": 1024},
    }


def session(it_s=0.5, step=300, card=None, resumed=None, preparing=120, image=90):
    return [
        (0, {"type": STARTED, "resumed_step": resumed, **({"card": card} if card else {})}),
        (preparing, {"type": PHASE, "phase": SAMPLING}),
        (preparing, {"type": COUNT, "phase": SAMPLING, "done": 0, "total": 2}),
        (preparing + image, {"type": COUNT, "phase": SAMPLING, "done": 1, "total": 2}),
        (preparing + 2 * image, {"type": COUNT, "phase": SAMPLING, "done": 2, "total": 2}),
        (preparing + 2 * image, {"type": PHASE, "phase": TRAINING}),
        (preparing + 2 * image + 600, {"type": PROGRESS, "step": step, "it_s": it_s}),
    ]


def trained(settings, events, state=runs.SELECTING):
    run = walk(create(config=settings), state)
    folder = paths.run_folder(run["id"])
    folder.mkdir(parents=True)
    lines = [json.dumps({**event, "ts": (BEGIN + timedelta(seconds=at)).isoformat()}) + "\n" for at, event in events]
    (folder / EVENTS_FILE).write_text("".join(lines), encoding="utf-8")
    return folder


def timing(card=cards.REFERENCE, family=MOSS, preset=MOSS_PRESET):
    return estimates.timing(get(family), preset, card)


@pytest.fixture
def server(trainers, roots, plugin_db):
    return trainers


def test_the_reference_card_without_a_past_run_gets_the_measured_times(server):
    found = timing()

    assert found["step"] == {"seconds": pytest.approx([MOSS_STEP] * 2), "source": estimates.REFERENCE}
    assert found["images"]["faithful"] == {"seconds": [163, 163], "side": 1024, "source": estimates.REFERENCE}
    assert found["preparing_seconds"] is None


def test_a_preset_that_keeps_blocks_is_told_the_time_of_the_preset_it_comes_from(server):
    kept = timing("GeForce RTX 4090", preset=f"{MOSS_PRESET}-7-blocks-kept")

    assert kept == timing("GeForce RTX 4090")
    assert kept["step"]["seconds"][1] < MOSS_STEP


def test_a_quality_nobody_timed_is_estimated_from_its_number_of_steps(server):
    assert timing()["images"]["fast"] == {"seconds": [81.5, 81.5], "side": 1024, "source": estimates.SCALED}


def test_another_known_card_gets_an_estimated_range(server):
    step = timing("GeForce RTX 3060")["step"]

    assert step["source"] == estimates.SCALED
    assert MOSS_STEP < step["seconds"][0] < step["seconds"][1]


@pytest.mark.parametrize("card", [None, "Radeon RX 7900 XTX"])
def test_an_unknown_card_is_told_the_time_of_the_reference_card_and_that_it_is_not_its_own(server, card):
    assert timing(card)["step"] == {"seconds": pytest.approx([MOSS_STEP] * 2), "source": estimates.OTHER}


OFFLOADED = {
    "qwen_image21": "qwen-image21-bf16-20-blocks-in-ram", "ideogram4": "ideogram4-int8_convrot-15-blocks-in-ram",
    "krea2": "krea2-int8_convrot-20-blocks-in-ram", "minimax_h3_image": "minimax-h3-image-int8_convrot-40-blocks-in-ram",
}


@pytest.mark.parametrize("family", OFFLOADED)
def test_a_family_kept_partly_in_ram_has_a_time_on_the_card_it_was_tried_on(server, family):
    found = timing(family=family, preset=OFFLOADED[family])
    (speeds,) = get(family).offloaded_speeds.values()

    assert found["step"] == {"seconds": pytest.approx([len(speeds) / sum(speeds)] * 2), "source": estimates.REFERENCE}
    assert found["images"]["faithful"]["source"] == estimates.REFERENCE


def test_the_times_of_h3_image_are_those_of_1024_pixels_which_it_was_tried_at(server):
    assert timing(family="minimax_h3_image", preset=OFFLOADED["minimax_h3_image"])["pixels"] == 1024**2


@pytest.mark.parametrize(("card", "preset"), [
    ("GeForce RTX 3060", OFFLOADED["qwen_image21"]), (cards.REFERENCE, "qwen-image21-int8_convrot-8-blocks-in-ram"),
    (cards.REFERENCE, "qwen-image21-bf16"), (cards.REFERENCE, None),
])
def test_a_family_kept_partly_in_ram_has_no_time_for_another_card_another_format_or_a_model_that_fits(server, card, preset):
    found = timing(card, "qwen_image21", preset)

    assert (found["step"], found["images"]) == (None, {})


def test_a_memory_preset_nobody_timed_gives_no_training_time_until_a_run_ended_here(server):
    assert timing(preset="fitted")["step"] is None
    assert timing(preset="fitted")["images"] == {}

    trained(config("fitted"), session(it_s=0.25))

    assert timing(preset="fitted")["step"] == {"seconds": [4, 4], "source": estimates.SERVER}


def test_the_past_runs_of_this_server_replace_the_reference(server):
    trained(config(), session())

    found = timing("GeForce RTX 3060")

    assert found["step"] == {"seconds": [2, 2], "source": estimates.SERVER}
    assert found["images"]["faithful"] == {"seconds": [90, 90], "side": 1024, "source": estimates.SERVER}
    assert found["preparing_seconds"] == 120


def test_a_past_run_is_brought_back_to_one_size_without_preservation(server):
    trained(config(extra=[AREA // 2], preservation=1.0, preservation_every=2), session(it_s=0.5))

    assert timing()["step"]["seconds"][0] == pytest.approx(2 / 0.75 / 1.64)


@pytest.mark.parametrize("events", [session(step=49), session(card="NVIDIA GeForce RTX 5090"), []])
def test_a_past_run_too_short_or_from_another_card_or_without_events_is_left_out(server, events):
    trained(config(), events)

    assert timing()["step"]["source"] == estimates.REFERENCE


def test_a_past_run_of_this_card_counts(server):
    trained(config(), session(card=f"{cards.MAKER}{cards.REFERENCE}"))

    assert timing()["step"]["source"] == estimates.SERVER


def test_a_run_that_did_not_end_its_training_is_left_out(server):
    trained(config(), session(), state=runs.FAILED)

    assert timing()["step"]["source"] == estimates.REFERENCE


def test_a_past_run_whose_events_cannot_be_read_is_left_out(server):
    folder = trained(config(), session())
    (folder / EVENTS_FILE).write_text("broken\n", encoding="utf-8")

    assert timing()["step"]["source"] == estimates.REFERENCE


def test_the_added_part_of_a_resumed_run_gives_no_preparing_time(server):
    trained(config(), session(resumed=100))

    assert timing()["preparing_seconds"] is None


@pytest.fixture
def dataset(server, catalogue, monkeypatch):
    monkeypatch.setattr(cards, "installed", lambda: cards.REFERENCE)
    monkeypatch.setattr(gpu_guard, "total_mib", lambda: 12282)
    return datasets.create(make_user(OWNER), "Portraits", "character", "zxq", "woman")


def filled(library, dataset, count):
    refs = [library.image(OWNER, f"{number}.png", color=(number, 0, 0)) for number in range(count)]
    return dataset_items.add(make_user(OWNER), dataset["id"], refs)["added"]


@pytest.mark.parametrize(("family", "steps", "quick"), [(MOSS, 900, 600), (KLEIN, 1200, 800)])
def test_the_presets_are_whole_sets_of_options_that_follow_the_family(library, dataset, family, steps, quick):
    filled(library, dataset, 17)
    found = estimates.presets_for(make_user(OWNER), dataset["id"], family, None)
    options = {preset["id"]: preset["options"] for preset in found["presets"]}

    assert list(options) == ["quick", "recommended", "trigger_only"]
    assert options["recommended"]["max_steps"] == steps
    assert options["quick"] == {**options["recommended"], "max_steps": quick, "sample_quality": "fast", "samples_at_start": False}
    assert options["trigger_only"] == {**options["recommended"], "preservation": 1.0, "preservation_every": 1}
    assert found["card"] == {"name": cards.REFERENCE, "total_mib": 12282}


@pytest.mark.parametrize("recipe, steps", [("style", 1500), ("object", 1200), ("creature", 900), ("clothing", 1200), ("place", 1500), ("pose", 1200)])
def test_every_type_but_character_on_moss_trains_with_the_trigger_word_only_from_the_recommended_preset(library, server, dataset, recipe, steps):
    held = datasets.create(make_user(OWNER), "Zyvrel", recipe, "zyvrel", "subject")
    filled(library, held, 17)
    options = {
        family: {preset["id"]: preset["options"] for preset in estimates.presets_for(make_user(OWNER), held["id"], family, None)["presets"]}
        for family in (MOSS, KLEIN)
    }

    assert {name: found["preservation"] for name, found in options[MOSS].items()} == {"quick": 0.0, "recommended": 1.0}
    assert options[MOSS]["recommended"]["max_steps"] == steps
    assert {name: found["preservation"] for name, found in options[KLEIN].items()} == {"quick": 0.0, "recommended": 0.0, "trigger_only": 1.0}


def test_the_presets_follow_the_images_left_in_the_dataset_and_say_what_they_start_from(library, dataset):
    items = filled(library, dataset, 41)
    asked = make_user(OWNER), dataset["id"], KLEIN, None
    many = estimates.presets_for(*asked)
    for item in items[17:]:
        dataset_items.set_state(make_user(OWNER), item["id"], "excluded")
    few = estimates.presets_for(*asked)

    assert [[preset["options"]["max_steps"] for preset in found["presets"]] for found in (many, few)] == [[1200, 1800, 1800], [800, 1200, 1200]]
    assert [found["basis"] for found in (many, few)] == [{"images": count, "reference_images": 17, "reference_steps": 1200} for count in (41, 17)]


def test_the_presets_are_refused_to_who_cannot_train_and_for_a_family_that_is_not_offered(dataset):
    with pytest.raises(Forbidden):
        estimates.presets_for(make_user(OUTSIDER), dataset["id"], MOSS, None)
    with pytest.raises(Invalid):
        estimates.presets_for(make_user(OWNER), dataset["id"], "unheard_of", None)
