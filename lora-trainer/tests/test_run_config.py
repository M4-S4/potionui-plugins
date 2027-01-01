import os
from dataclasses import replace
from types import SimpleNamespace

import pytest
import yaml

from backend import dataset_items, dataset_versions, datasets, extra_loras, paths, run_config, run_options, runs, tuning
from backend.errors import Invalid
from backend.recipes import CHARACTER, CREATURE, OBJECT, STYLE
from engine import CONFIG_SCHEMA
from engine.config import ABSOLUTE_PATH_PATTERN, LORA_KINDS, ROOT_RULES, load_config
from engine.errors import EngineError
from engine.families import FAMILIES, get

from .dataset_support import OWNER, make_user
from .weight_support import catalogue, moss_file  # noqa: F401

DATASET = {"trigger_word": "zxq", "class_word": "woman"}
MAX_STEPS = 100
SEED_LIMIT = 2**31 - 1
FOUND = {
    "denoiser": {"model_id": "dit", "sha256": "a" * 64, "format": "int8_convrot"},
    "text_encoder": {"model_id": "te", "sha256": "b" * 64},
    "vae": {"model_id": "ae", "sha256": "c" * 64},
}
TYPES = {"denoiser": "diffusion_model", "text_encoder": "text_encoder", "vae": "vae"}
MAX_HOURS = 12
PROMPT = "zxq woman, reading a book"


@pytest.fixture(autouse=True)
def no_speed_lora(catalogue):  # noqa: F811
    return catalogue


def settle(raw, recipe=CHARACTER):
    return run_options.settle(recipe, get("moss_image"), DATASET, raw)


def test_a_run_takes_the_preservation_of_its_type_unless_asked_otherwise():
    animal = tuning.tuned(CREATURE, get("moss_image"), 17)

    assert [settle(raw, animal)["preservation"] for raw in (None, {"preservation": 0})] == [1.0, 0]
    assert settle(None)["preservation"] == 0


def refusal(raw):
    with pytest.raises(Invalid) as caught:
        settle(raw)
    return caught.value


def compose(options=None, found=FOUND):
    adapter = get("moss_image")
    return run_config.compose(adapter, CHARACTER, DATASET, settle(options or {}), found, MAX_HOURS)


def strings(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from strings(item)
    elif isinstance(value, str):
        yield value


@pytest.mark.parametrize("raw", [None, {}])
def test_no_option_gives_the_recipe_defaults_and_a_random_seed(raw):
    options = settle(raw)
    seed = options.pop("seed")

    assert options == {
        "rank": 16,
        "alpha": 16.0,
        "learning_rate": 1e-4,
        "max_steps": 900,
        "resolution": 1024,
        "scheduler": "constant",
        "warmup_steps": 0,
        "checkpoint_every": 300,
        "sample_every": 300,
        "upscale": False,
        "sample_quality": "faithful",
        "samples_at_start": True,
        "sample_side": 1024,
        "sample_prompts": [
            "zxq woman, head-and-shoulders portrait facing the camera, in an office with large windows and cool daylight",
            "zxq woman, full-body shot, walking in a park on a sunny day",
        ],
        "images_per_prompt": 1,
        "anchor_weight": 0.0,
        "rank_floor": 0,
        "face_weight": 1.0,
        "weight_on_face": 1.0,
        "preservation": 0.0,
        "preservation_every": 1,
        "ema_decay": 0.0,
        "extra_resolutions": [768],
        "caption_dropout": 0.05,
        "lora_kind": "lora",
    }
    assert 0 <= seed <= SEED_LIMIT
    assert len({settle(raw)["seed"] for _ in range(5)}) > 1


def test_the_default_alpha_follows_the_rank_asked_for():
    assert [settle(raw)["alpha"] for raw in ({}, {"rank": 32}, {"rank": 32, "alpha": 8})] == [16.0, 32.0, 8.0]


def tuned(family, recipe, images):
    return tuning.tuned(recipe, get(family), images)


@pytest.mark.parametrize("family, recipe, images, steps", [
    ("moss_image", CHARACTER, 17, 900), ("moss_image", CHARACTER, 10, 600), ("moss_image", CHARACTER, 30, 1200), ("moss_image", CHARACTER, 200, 1800),
    ("flux2_klein", CHARACTER, 17, 1200), ("moss_image", STYLE, 20, 1500), ("moss_image", STYLE, 50, 2400),
    ("moss_image", OBJECT, 15, 1200), ("sdxl", STYLE, 27, 900), ("anima", STYLE, 20, 2100),
])
def test_the_steps_grow_slower_than_the_images_from_the_number_each_model_and_recipe_starts_at(family, recipe, images, steps):
    assert tuned(family, recipe, images).max_steps == steps


@pytest.mark.parametrize("recipe", [CHARACTER, STYLE, OBJECT])
def test_every_step_count_ends_on_a_checkpoint_never_falls_with_more_images_and_stays_within_twice_the_start(recipe):
    steps = [tuned("moss_image", recipe, images).max_steps for images in range(201)]

    assert steps == sorted(steps) and steps[0] == steps[recipe.min_images] and steps[-1] == 2 * recipe.max_steps
    assert not [count for count in steps if count % recipe.checkpoint_every]


def test_only_the_steps_change_with_the_images():
    assert replace(tuned("moss_image", STYLE, 80), max_steps=STYLE.max_steps) == tuned("moss_image", STYLE, STYLE.step_images)


def test_anima_learns_a_style_or_an_object_at_the_rate_its_makers_advise_and_a_person_at_the_rate_that_was_tried():
    assert [tuned("anima", recipe, 20).learning_rate for recipe in (CHARACTER, STYLE, OBJECT)] == [1e-4, 2e-5, 2e-5]


@pytest.mark.parametrize("resolution, extras", [(1024, [768]), (768, []), (512, [])])
def test_a_character_also_trains_at_the_default_smaller_side_only_below_the_chosen_resolution(resolution, extras):
    assert settle({"resolution": resolution})["extra_resolutions"] == extras


def test_h3_image_offers_2048_pixels_that_a_run_has_to_choose():
    def settled(raw):
        return run_options.settle(CHARACTER, get("minimax_h3_image"), DATASET, raw)

    usual, large = settled({}), settled({"resolution": 2048, "sample_side": 2048})

    assert (usual["resolution"], usual["extra_resolutions"], usual["sample_side"]) == (1024, [768], 1024)
    assert (large["resolution"], large["extra_resolutions"], large["sample_side"]) == (2048, [], 2048)
    assert settled({"resolution": 2048, "extra_resolutions": [1024]})["extra_resolutions"] == [1024]


@pytest.mark.parametrize("family", [family for family in FAMILIES if family != "minimax_h3_image"])
def test_no_other_family_trains_above_1024_pixels(family):
    assert max(run_options.choices(get(family))["resolution"]) == 1024


def test_the_default_extra_side_is_left_out_for_a_family_that_does_not_train_at_it():
    adapter = SimpleNamespace(resolutions=(512, 1024), larger_resolutions={}, sample_profiles=get("moss_image").sample_profiles, lora_kinds=LORA_KINDS)

    assert run_options.settle(CHARACTER, adapter, DATASET, {})["extra_resolutions"] == []


def test_the_default_intervals_are_capped_to_a_short_run():
    options = settle({"max_steps": MAX_STEPS})

    assert (options["checkpoint_every"], options["sample_every"]) == (MAX_STEPS, MAX_STEPS)


@pytest.mark.parametrize("name, value", [
    ("rank", 1), ("rank", 128),
    ("alpha", 128), ("alpha", 0.001),
    ("learning_rate", 1e-6), ("learning_rate", 1e-2),
    ("max_steps", 1), ("max_steps", 20000),
    ("resolution", 512), ("resolution", 768),
    ("scheduler", "cosine"),
    ("warmup_steps", 0), ("warmup_steps", MAX_STEPS),
    ("seed", 0), ("seed", SEED_LIMIT),
    ("checkpoint_every", 1), ("checkpoint_every", MAX_STEPS),
    ("sample_every", 0), ("sample_every", MAX_STEPS),
    ("sample_prompts", [PROMPT]), ("sample_prompts", [PROMPT] * 4), ("sample_prompts", ["x" * 500]),
    ("images_per_prompt", 1), ("images_per_prompt", 4),
    ("upscale", True), ("upscale", False),
    ("sample_quality", "faithful"), ("sample_quality", "fast"),
    ("anchor_weight", 0.0), ("anchor_weight", 1000.0), ("rank_floor", 0), ("rank_floor", 16),
    ("face_weight", 0.0), ("face_weight", 1.0), ("weight_on_face", 0.0), ("weight_on_face", 1.0), ("preservation", 0.0), ("preservation", 1000.0),
    ("preservation_every", 1), ("preservation_every", 100), ("ema_decay", 0.0), ("ema_decay", 0.98), ("ema_decay", 0.9999),
    ("extra_resolutions", []), ("extra_resolutions", [768, 512]), ("caption_dropout", 0.0), ("caption_dropout", 0.5), ("lora_kind", "lora"), ("lora_kind", "lokr"),
])
def test_a_value_inside_the_bounds_is_kept(name, value):
    raw = {"max_steps": MAX_STEPS, name: value} if name != "max_steps" else {name: value}

    assert settle(raw)[name] == value


@pytest.mark.parametrize("name, value", [
    ("rank", 0), ("rank", 129), ("rank", 16.0), ("rank", True), ("rank", "16"),
    ("alpha", 0), ("alpha", -1.0), ("alpha", 128.5), ("alpha", True), ("alpha", "1"), ("alpha", float("nan")), ("alpha", float("inf")),
    ("learning_rate", 1e-7), ("learning_rate", 0.011), ("learning_rate", "1e-4"), ("learning_rate", float("-inf")),
    ("max_steps", 0), ("max_steps", 20001), ("max_steps", 10.0),
    ("resolution", 640), ("resolution", "1024"), ("resolution", 1024.0),
    ("scheduler", "linear"), ("scheduler", 1),
    ("warmup_steps", -1), ("warmup_steps", MAX_STEPS + 1),
    ("seed", -1), ("seed", SEED_LIMIT + 1), ("seed", 1.0),
    ("checkpoint_every", 0), ("checkpoint_every", MAX_STEPS + 1),
    ("sample_every", -1), ("sample_every", MAX_STEPS + 1),
    ("sample_prompts", []), ("sample_prompts", [PROMPT] * 5), ("sample_prompts", ["two\nlines"]),
    ("sample_prompts", [""]), ("sample_prompts", ["   "]), ("sample_prompts", ["x" * 501]), ("sample_prompts", PROMPT),
    ("sample_prompts", [3]),
    ("images_per_prompt", 0), ("images_per_prompt", 5), ("images_per_prompt", True), ("images_per_prompt", 2.0),
    ("upscale", 1), ("upscale", "yes"), ("upscale", None),
    ("sample_quality", "turbo"), ("sample_quality", "Fast"), ("sample_quality", 25), ("sample_quality", None),
    ("sample_quality", ["fast"]),
    ("learning_rates", 1e-4),
    ("anchor_weight", -0.1), ("anchor_weight", 1000.5), ("anchor_weight", True), ("rank_floor", -1), ("rank_floor", 17),
    ("rank_floor", 1.0), ("face_weight", 1.1), ("face_weight", -0.1), ("weight_on_face", 1.1), ("weight_on_face", -0.1), ("preservation", -1), ("preservation", "1"),
    ("ema_decay", -0.1), ("ema_decay", 1), ("ema_decay", True), ("ema_decay", "0.98"), ("preservation_every", 0), ("preservation_every", 101), ("preservation_every", 2.0), ("preservation_every", True),
    ("extra_resolutions", [1024]), ("extra_resolutions", [640]), ("extra_resolutions", [768, 768]), ("extra_resolutions", 768),
    ("extra_resolutions", [768.0]), ("caption_dropout", -0.1), ("caption_dropout", 1), ("caption_dropout", True), ("caption_dropout", "0.05"), ("lora_kind", "LoKr"), ("lora_kind", "loha"), ("lora_kind", None),
])
def test_a_value_outside_the_bounds_or_of_another_type_is_refused_and_named(name, value):
    raw = {"max_steps": MAX_STEPS, name: value} if name != "max_steps" else {name: value}

    error = refusal(raw)

    assert error.code == "invalid_option"
    assert error.items == (name,)
    assert error.message.startswith(f"{name}: ")


def test_an_unknown_sample_quality_is_refused_with_the_profiles_of_the_family():
    assert refusal({"sample_quality": "turbo"}).message == "sample_quality: one of faithful, fast"


def test_options_that_are_not_a_mapping_are_refused():
    assert refusal(["rank"]).code == "invalid_option"


def test_the_composed_config_has_every_engine_section_but_the_run_id_and_the_cache_folder_and_no_path():
    config = compose()

    assert set(config) == set(ROOT_RULES) - {"run_id", "cache_dir"}
    assert all("path" not in entry for entry in config["weights"].values())
    assert "version_dir" not in config["dataset"]
    assert not [text for text in strings(config) if ABSOLUTE_PATH_PATTERN.match(text)]


def test_the_composed_config_carries_the_options_the_family_and_the_measured_preset():
    adapter = get("moss_image")
    options = settle({"rank": 8, "resolution": 512, "sample_prompts": [PROMPT] * 3, "seed": 9})
    preset = next(entry for entry in adapter.memory_presets if entry["format"] == "int8_convrot")

    config = run_config.compose(adapter, CHARACTER, DATASET, options, FOUND, MAX_HOURS)

    assert (config["schema"], config["family"], config["seed"]) == (CONFIG_SCHEMA, "moss_image", 9)
    assert config["weights"] == FOUND
    assert config["lora"]["rank"] == 8
    assert config["buckets"] == {"area": 512 * 512, "step": 64, "upscale": False}
    assert config["checkpoints"] == {"every_steps": 300, "keep_optimizer": False}
    assert config["noise"] == adapter.noise
    assert config["training"]["max_hours"] == MAX_HOURS
    assert config["samples"]["prompts"] == [PROMPT] * 3
    assert config["samples"]["seeds"] == [1, 2, 3]
    assert config["memory_preset"] == {key: value for key, value in preset.items() if key not in ("format", "lora_compute")}
    assert config["dataset"] == {"trigger": "zxq", "class_word": "woman", "caption_dropout": 0.05, "flip": False}


@pytest.mark.parametrize("options, steps", [({}, 50), ({"sample_quality": "faithful"}, 50), ({"sample_quality": "fast"}, 25)])
def test_the_composed_samples_are_drawn_with_the_steps_of_the_chosen_profile_the_faithful_one_when_none_is_asked(options, steps):
    config = compose({"sample_prompts": [PROMPT], **options})

    assert config["samples"] == {
        "every_steps": 300, "steps": steps, "cfg": 3.0, "shift": 5.0, "prompts": [PROMPT], "seeds": [1],
        "profile": options.get("sample_quality", "faithful"), "at_start": True, "side": 1024,
    }


def test_several_images_per_prompt_draw_every_prompt_again_with_another_seed():
    samples = compose({"sample_prompts": [PROMPT, "zxq woman, asleep"], "images_per_prompt": 2})["samples"]

    assert samples["prompts"] == [PROMPT, "zxq woman, asleep"] * 2
    assert samples["seeds"] == [1, 2, 3, 4]


@pytest.mark.parametrize("at_start", [True, False])
def test_the_samples_before_training_option_reaches_the_config(at_start):
    assert compose({"sample_prompts": [PROMPT], "samples_at_start": at_start})["samples"]["at_start"] is at_start


@pytest.mark.parametrize("side", [768, 1024])
def test_the_sample_size_option_reaches_the_config_whatever_the_training_resolution(side):
    config = compose({"sample_prompts": [PROMPT], "resolution": 768, "sample_side": side})
    assert (config["samples"]["side"], config["buckets"]["area"]) == (side, 768 * 768)


@pytest.mark.parametrize("value", [640, "768", None])
def test_the_sample_size_option_must_be_one_of_the_resolutions_of_the_family(value):
    with pytest.raises(Invalid) as caught:
        settle({"sample_side": value})
    assert caught.value.items == ("sample_side",)


@pytest.mark.parametrize("value", ["yes", 1, None])
def test_the_samples_before_training_option_must_be_true_or_false(value):
    with pytest.raises(Invalid) as caught:
        settle({"samples_at_start": value})
    assert caught.value.items == ("samples_at_start",)


def test_the_int8_preset_compiles_the_blocks_and_computes_the_lora_in_the_model_precision():
    config = compose()

    assert config["memory_preset"]["compile"] == "blocks"
    assert config["lora"]["compute"] == "model"


def test_a_lokr_keeps_the_float32_computation_the_engine_asks_for(tmp_path):
    config = compose({"lora_kind": "lokr"})
    document = run_config.document({"id": "01M4NGDDGASNZ1SFY7236C95QW", "config": config}, {role: tmp_path / f"{role}.safetensors" for role in FOUND}, tmp_path)

    loaded = run_config.parse(document, tmp_path)

    assert (loaded.lora.kind, loaded.lora.compute) == ("lokr", "float32")
    assert loaded.memory_preset.compile == "blocks"


def test_a_denoiser_format_without_a_measured_preset_is_refused():
    found = {**FOUND, "denoiser": {**FOUND["denoiser"], "format": "bf16"}}

    with pytest.raises(Invalid) as caught:
        compose(found=found)

    assert caught.value.code == "no_memory_preset"
    assert caught.value.message == "No measured memory preset exists for this base model format yet. Use the int8 base model."


def test_the_document_adds_the_run_id_and_the_absolute_paths_and_the_engine_reads_it(tmp_path):
    config = compose()
    weight_paths = {role: tmp_path / f"{role}.safetensors" for role in FOUND}
    run = {"id": "01M4NGDDGASNZ1SFY7236C95QW", "config": config}

    document = run_config.document(run, weight_paths, tmp_path / "version")
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(document), encoding="utf-8")
    loaded = load_config(tmp_path / "config.yaml")

    assert loaded.run_id == run["id"]
    assert loaded.weights.vae.path == str(tmp_path / "vae.safetensors")
    assert loaded.dataset.version_dir == str(tmp_path / "version")
    assert "run_id" not in config
    assert all("path" not in entry for entry in config["weights"].values())


def test_the_document_makes_relative_paths_absolute(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    run = {"id": "01M4NGDDGASNZ1SFY7236C95QW", "config": compose()}

    document = run_config.document(run, {role: f"models/{role}.safetensors" for role in FOUND}, "versions/one")

    assert document["dataset"]["version_dir"] == str(tmp_path / "versions" / "one")
    assert [document["weights"][role]["path"] for role in FOUND] == [
        str(tmp_path / "models" / f"{role}.safetensors") for role in FOUND
    ]


def test_a_config_that_cannot_be_written_leaves_no_file_behind(tmp_path):
    with pytest.raises(yaml.YAMLError):
        run_config.parse({"schema": object()}, tmp_path)

    assert os.listdir(tmp_path) == []


@pytest.fixture
def stored_run(trainers, library, catalogue):
    owner = make_user(OWNER)
    dataset = datasets.create(owner, "Portraits", "character", "zxq", "woman")
    refs = [library.image(OWNER, f"{number}.png") for number in range(2)]
    for item in dataset_items.add(owner, dataset["id"], refs)["added"]:
        dataset_items.set_caption(owner, item["id"], "smiling")
    version = dataset_versions.freeze(owner, dataset["id"])
    for role, entry in FOUND.items():
        catalogue.add(entry["model_id"], TYPES[role], entry["sha256"], build=moss_file if role == "denoiser" else None)
    run = runs.insert(OWNER, version["id"], FOUND["denoiser"]["model_id"], FOUND["denoiser"]["sha256"], compose())
    run_dir = paths.run_dir(paths.roots(), run["id"])
    run_dir.mkdir(parents=True)
    return run, run_dir, paths.version_dir(paths.roots(), dataset["id"], version["id"])


def written(run_dir):
    return yaml.safe_load((run_dir / run_config.CONFIG_FILE).read_text(encoding="utf-8"))


def test_write_gives_the_stored_config_with_the_run_id_and_the_present_paths(stored_run, catalogue):
    run, run_dir, version_dir = stored_run

    run_config.write(run, run_dir)

    document = written(run_dir)
    assert load_config(run_dir / run_config.CONFIG_FILE).run_id == run["id"]
    assert document["dataset"].pop("version_dir") == str(version_dir)
    assert version_dir.is_absolute()
    for role, entry in FOUND.items():
        assert document["weights"][role].pop("path") == str(catalogue.models[entry["model_id"]]["path"])
    assert document.pop("run_id") == run["id"]
    assert document.pop("cache_dir") == str(paths.roots().runs.parent / "cache")
    assert document == run["config"]
    assert sorted(os.listdir(run_dir)) == [run_config.CONFIG_FILE]


@pytest.mark.parametrize("steps", [50, 25, 40])
def test_write_keeps_the_sample_steps_stored_with_the_run_whatever_the_profiles_of_the_family_are(stored_run, steps):
    run, run_dir, _ = stored_run
    stored = {**run, "config": {**run["config"], "samples": {**run["config"]["samples"], "steps": steps}}}

    run_config.write(stored, run_dir)

    assert load_config(run_dir / run_config.CONFIG_FILE).samples.steps == steps


def test_a_weight_file_moved_since_the_last_write_is_found_again(stored_run, catalogue):
    run, run_dir, _ = stored_run
    run_config.write(run, run_dir)
    moved = catalogue.directory / "elsewhere.safetensors"
    catalogue.move("ae", moved)

    run_config.write(run, run_dir)

    assert written(run_dir)["weights"]["vae"]["path"] == str(moved)


def test_a_weight_file_that_is_gone_stops_the_write(stored_run, catalogue):
    run, run_dir, _ = stored_run
    catalogue.models["te"]["path"] = None

    with pytest.raises(Invalid) as caught:
        run_config.write(run, run_dir)

    assert caught.value.code == "model_not_available"


def test_a_weight_file_replaced_by_another_since_the_run_was_created_stops_the_write(stored_run, catalogue):
    run, run_dir, _ = stored_run
    catalogue.models["ae"]["sha256"] = "f" * 64

    with pytest.raises(Invalid) as caught:
        run_config.write(run, run_dir)

    assert caught.value.code == "model_changed"
    assert os.listdir(run_dir) == []


def test_a_dataset_version_that_no_longer_exists_stops_the_write(stored_run):
    run, run_dir, _ = stored_run

    with pytest.raises(Invalid) as caught:
        run_config.write({**run, "dataset_version_id": "01M4NGDDGASNZ1SFY7236C95QW"}, run_dir)

    assert caught.value.code == "dataset_version_not_available"


def test_a_stored_config_the_engine_refuses_stops_the_write(stored_run):
    run, run_dir, _ = stored_run
    broken = {**run, "config": {**run["config"], "lora": {**run["config"]["lora"], "rank": 0}}}

    with pytest.raises(EngineError):
        run_config.write(broken, run_dir)


def test_the_rank_floor_is_bounded_by_the_rank_asked_with_it():
    assert settle({"rank": 4, "rank_floor": 4})["rank_floor"] == 4
    assert refusal({"rank": 4, "rank_floor": 5}).items == ("rank_floor",)


def test_extra_resolutions_are_any_other_side_of_the_family_largest_first():
    assert settle({"resolution": 768, "extra_resolutions": [512, 1024]})["extra_resolutions"] == [1024, 512]
    assert refusal({"resolution": 768, "extra_resolutions": [768]}).items == ("extra_resolutions",)


def test_quality_options_left_at_their_defaults_write_nothing_into_the_config():
    config = compose({"extra_resolutions": []})
    assert set(config["lora"]) == {"rank", "alpha", "targets", "compute"}
    assert "extra_areas" not in config["buckets"]
    assert {"loss_mask", "face_loss", "preservation", "preservation_every", "ema_decay"}.isdisjoint(config["training"])


def test_quality_options_go_into_the_engine_sections_and_the_engine_reads_them(tmp_path):
    config = compose({"anchor_weight": 0.5, "rank_floor": 2, "face_weight": 0.25, "weight_on_face": 0.1, "preservation": 1.5, "preservation_every": 6, "ema_decay": 0.98, "extra_resolutions": [512, 768], "lora_kind": "lokr"})
    run = {"id": "01M4NGDDGASNZ1SFY7236C95QW", "config": config}
    document = run_config.document(run, {role: tmp_path / f"{role}.safetensors" for role in FOUND}, tmp_path / "version")
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(document), encoding="utf-8")
    loaded = load_config(tmp_path / "config.yaml")
    assert (loaded.lora.anchor_weight, loaded.lora.rank_by_sigma, loaded.lora.kind) == (0.5, 2, "lokr")
    assert loaded.training.face_loss == 0.1
    assert loaded.training.ema_decay == 0.98
    assert (loaded.training.loss_mask, loaded.training.preservation, loaded.training.preservation_every) == (0.25, 1.5, 6)
    assert loaded.buckets.extra_areas == (768 * 768, 512 * 512)


def test_a_default_character_run_trains_at_two_sizes_and_drops_some_captions():
    config = compose()
    assert (config["buckets"]["area"], config["buckets"]["extra_areas"]) == (1024 * 1024, [768 * 768])
    assert config["dataset"]["caption_dropout"] == 0.05
    assert compose({"caption_dropout": 0.0})["dataset"]["caption_dropout"] == 0.0


def test_the_preservation_interval_is_left_out_of_the_config_while_preservation_is_off():
    assert "preservation_every" not in compose({"preservation_every": 6})["training"]


@pytest.mark.parametrize("upscale", [True, False])
def test_the_composed_config_enlarges_small_images_only_when_the_option_asks_for_it(upscale):
    assert compose({"upscale": upscale})["buckets"]["upscale"] is upscale


def test_new_periods_replace_the_stored_ones_and_leave_the_rest_of_the_config_alone():
    config = compose({"max_steps": 600})

    changed = run_options.with_periods(config, {"checkpoint_every": 100, "sample_every": 0})

    assert (changed["checkpoints"]["every_steps"], changed["samples"]["every_steps"]) == (100, 0)
    assert {key: value for key, value in changed.items() if key not in ("checkpoints", "samples")} == {
        key: value for key, value in config.items() if key not in ("checkpoints", "samples")
    }
    assert changed["checkpoints"]["keep_optimizer"] == config["checkpoints"]["keep_optimizer"]
    assert changed["samples"]["prompts"] == config["samples"]["prompts"]
    assert config == compose({"max_steps": 600, "seed": config["seed"]})


def test_a_period_left_out_keeps_its_stored_value():
    config = compose({"max_steps": 600, "checkpoint_every": 200, "sample_every": 150})

    changed = run_options.with_periods(config, {"sample_every": 50})

    assert (changed["checkpoints"]["every_steps"], changed["samples"]["every_steps"]) == (200, 50)


@pytest.mark.parametrize("name, value", [
    ("checkpoint_every", 600), ("checkpoint_every", 1), ("sample_every", 0), ("sample_every", 600),
])
def test_a_period_inside_the_bounds_of_the_run_is_kept(name, value):
    assert run_options.with_periods(compose({"max_steps": 600}), {name: value})[
        "checkpoints" if name == "checkpoint_every" else "samples"
    ]["every_steps"] == value


@pytest.mark.parametrize("name, value", [
    ("checkpoint_every", 0), ("checkpoint_every", 601), ("sample_every", -1), ("sample_every", 601),
    ("checkpoint_every", 2.0), ("sample_every", True), ("checkpoint_every", "10"),
])
def test_a_period_outside_the_bounds_of_the_run_or_not_a_whole_number_is_refused_and_named(name, value):
    with pytest.raises(Invalid) as caught:
        run_options.with_periods(compose({"max_steps": 600}), {name: value})

    assert (caught.value.code, caught.value.items) == ("invalid_option", (name,))


@pytest.mark.parametrize("value", [1e-6, 3e-4, 1e-2])
def test_a_learning_rate_inside_the_bounds_replaces_the_stored_one(value):
    config = compose()

    changed = run_options.with_learning_rate(config, value)

    assert changed["optimizer"] == {**config["optimizer"], "lr": float(value)}
    assert {key: item for key, item in changed.items() if key != "optimizer"} == {
        key: item for key, item in config.items() if key != "optimizer"
    }


@pytest.mark.parametrize("value", [0, 1e-7, 0.011, True, "0.001", None])
def test_a_learning_rate_outside_the_bounds_or_not_a_number_is_refused(value):
    with pytest.raises(Invalid) as caught:
        run_options.with_learning_rate(compose(), value)

    assert (caught.value.code, caught.value.items) == ("invalid_option", ("learning_rate",))


def test_a_sample_prompt_of_one_line_is_kept():
    assert run_options.sample_prompt(PROMPT) == PROMPT


@pytest.mark.parametrize("value", ["", "   ", "two\nlines", "x" * 501, 3, None, [PROMPT]])
def test_a_sample_prompt_that_is_blank_too_long_on_several_lines_or_not_text_is_refused(value):
    with pytest.raises(Invalid) as caught:
        run_options.sample_prompt(value)

    assert (caught.value.code, caught.value.items) == ("invalid_option", ("prompt",))


TURBO = get("moss_image").sample_profiles["turbo"]["speed_lora"]["sha256"]


def test_a_speed_lora_profile_is_offered_only_while_its_file_is_on_the_server_as_a_lora(catalogue):  # noqa: F811
    adapter = get("moss_image")
    assert run_options.choices(adapter)["sample_quality"] == ["faithful", "fast"]
    catalogue.add("not-a-lora", "diffusion_model", TURBO)
    assert run_options.choices(adapter)["sample_quality"] == ["faithful", "fast"]
    catalogue.models["not-a-lora"]["path"] = None
    catalogue.add("turbo", "lora", TURBO)
    assert run_options.choices(adapter)["sample_quality"] == ["faithful", "fast", "turbo"]
    assert list(extra_loras.profiles(adapter)) == ["faithful", "fast", "turbo"]


def test_a_speed_lora_profile_composes_samples_with_its_steps_and_the_file_it_found(catalogue):  # noqa: F811
    catalogue.add("turbo", "lora", TURBO)

    samples = compose({"sample_prompts": [PROMPT], "sample_quality": "turbo"})["samples"]

    assert (samples["steps"], samples["cfg"], samples["shift"], samples["profile"]) == (8, 1.0, 5.0, "turbo")
    assert samples["speed_lora"] == {"model_id": "turbo", "sha256": TURBO, "strength": 1.0}
    assert "speed_lora" not in compose({"sample_prompts": [PROMPT]})["samples"]


def test_a_speed_lora_gone_between_the_check_and_the_launch_refuses_the_launch(catalogue):  # noqa: F811
    catalogue.add("turbo", "lora", TURBO)
    options = settle({"sample_prompts": [PROMPT], "sample_quality": "turbo"})
    catalogue.models["turbo"]["path"] = None

    with pytest.raises(Invalid) as caught:
        run_config.compose(get("moss_image"), CHARACTER, DATASET, options, FOUND, MAX_HOURS)

    assert caught.value.code == "speed_lora_not_available"


def test_write_gives_the_engine_the_present_path_of_the_speed_lora(stored_run, catalogue):  # noqa: F811
    run, run_dir, _ = stored_run
    path = catalogue.add("turbo", "lora", TURBO)
    speed = {"model_id": "turbo", "sha256": TURBO, "strength": 1.0}
    stored = {**run, "config": {**run["config"], "samples": {**run["config"]["samples"], "speed_lora": speed}}}

    run_config.write(stored, run_dir)

    assert load_config(run_dir / run_config.CONFIG_FILE).samples.speed_lora.path == str(path)
    assert "path" not in stored["config"]["samples"]["speed_lora"]


def test_write_gives_the_engine_the_present_path_of_the_training_lora(stored_run, catalogue):  # noqa: F811
    run, run_dir, _ = stored_run
    wanted = get("minimax_h3_image").training_lora["sha256"]
    path = catalogue.add("adapter", "lora", wanted)
    adapter = {"model_id": "adapter", "sha256": wanted, "strength": 1.0}
    stored = {**run, "config": {**run["config"], "training": {**run["config"]["training"], "training_lora": adapter}}}

    run_config.write(stored, run_dir)

    assert load_config(run_dir / run_config.CONFIG_FILE).training.training_lora.path == str(path)
    assert "path" not in stored["config"]["training"]["training_lora"]
