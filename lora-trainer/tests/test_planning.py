import json
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from functools import partial

import pytest

import src.plugin_api.limits as core_limits
from backend import access, base_models, caption_types, compat, dataset_items, dataset_versions, datasets, disk, gpu_guard, limits, paths, planning, runs
from backend.api import router
from backend.errors import Forbidden, Invalid
from backend.recipes import CHARACTER
from engine.config import ABSOLUTE_PATH_PATTERN, SCHEDULERS
from engine import families
from engine.families import Layout, get
from engine.families.moss_image import MossImageAdapter
from engine.families.sdxl import SdxlAdapter
from src.plugin_api.limits import LimitStatus

from .conftest import store_settings
from .dataset_support import ADMIN, OUTSIDER, OWNER, TRAINERS, make_user
from .test_run_config import strings
from .weight_support import (  # noqa: F401
    anima_file, catalogue, flux3_file, ideogram_file, int8_file, klein_file, krea2_file, minimax_h3_image_file, moss_file, qwen_image21_file, sdxl_file,
    z_image_file,
)

VALIDATED = "0.4.0"
SIDE = 64
COUNT = CHARACTER.min_images + 2
MODELS = {"denoiser": "dit", "text_encoder": "te", "vae": "ae"}
TYPES = {"denoiser": "diffusion_model", "text_encoder": "text_encoder", "vae": "vae"}
SHAS = {"denoiser": "1" * 64, "text_encoder": "2" * 64, "vae": "3" * 64}
REQUEST = {"models": MODELS}
FREE_MIB = 10369
TOTAL_MIB = 12282
MOSS_PRESET = "01M52YQH5XRAH60J82RY5NTM2V"
INT8_NEEDS = {"vram_mib": 9854 - 740 + 879, "ram_gb": 24, "text_encoder_on_cpu": True, "text_encoder_gpu_min_free_mib": 9200, "card_gb": 12, "steps_per_second": 0.391, "estimated": False, "preservation_slowdown": 2.28, "pixels": 1048576}
SHIPPED = SimpleNamespace(modes={"txt2img": SimpleNamespace(forms=[SimpleNamespace(fields=[
    SimpleNamespace(name="text_encoder", children=None, configuration={"recommendations": [{"name": "encoder.safetensors", "sha256": SHAS["text_encoder"]}]}),
    SimpleNamespace(name="vae", children=None, configuration={"recommendations": [{"name": "ae.safetensors", "sha256": SHAS["vae"]}]}),
])])})
PLENTY = 10**15
ESTIMATE_PARTS = {"text_cache", "latent_cache", "checkpoints", "samples", "logs", "total"}


def app(version=VALIDATED):
    return SimpleNamespace(version=version)


def distinct_vectors(paths):
    return [[1.0 if column == row else 0.0 for column in range(len(paths))] for row in range(len(paths))]


def one_face_each(paths, min_score):
    return [[{"x": 0, "y": 0, "width": 10, "height": 10, "score": 0.9, "landmarks": []}] for _ in paths]


@pytest.fixture
def world(trainers, library, catalogue, monkeypatch):
    from src.plugin_api import media, presets

    monkeypatch.setattr(media, "embed_images", distinct_vectors)
    monkeypatch.setattr(media, "detect_faces", one_face_each)
    monkeypatch.setattr(disk, "free_bytes", lambda path: PLENTY)
    monkeypatch.setattr(gpu_guard, "free_mib", lambda: FREE_MIB)
    monkeypatch.setattr(gpu_guard, "total_mib", lambda: TOTAL_MIB)
    monkeypatch.setattr(presets, "preset_template", lambda preset_id: SHIPPED if preset_id == MOSS_PRESET else None)
    for role, model_id in MODELS.items():
        catalogue.add(model_id, TYPES[role], SHAS[role], build=int8_file if role == "denoiser" else None, visible_to=(OWNER,))
    owner = make_user(OWNER)
    dataset = datasets.create(owner, "Portraits", "character", "zxq", "woman")

    def fill(count=COUNT):
        refs = [library.image(OWNER, f"{number}.png", size=(SIDE, SIDE), color=(number * 9, 0, 0)) for number in range(count)]
        added = dataset_items.add(owner, dataset["id"], refs)["added"]
        for item in added:
            dataset_items.set_caption(owner, item["id"], "smiling")
        return refs, added

    return SimpleNamespace(owner=owner, dataset=dataset, fill=fill, library=library, catalogue=catalogue)


def preflight(world, user=None, version=VALIDATED, request=REQUEST):
    return planning.preflight(user or world.owner, app(version), world.dataset["id"], request)


def create(world, user=None, version=VALIDATED, request=REQUEST):
    return planning.create(user or world.owner, app(version), world.dataset["id"], request)


def blocking(result):
    return {(finding["code"], finding["item_id"]) for finding in result["findings"] if finding["severity"] == "blocking"}


def refused(error_class, call, *arguments, **keywords):
    with pytest.raises(error_class) as caught:
        call(*arguments, **keywords)
    return caught.value


def scratch_entries():
    folder = paths.roots().tmp
    return sorted(folder.iterdir()) if folder.is_dir() else []


def test_an_unreadable_image_and_an_empty_caption_are_listed_together_and_no_run_is_created(world):
    refs, items = world.fill()
    world.library.delete(refs[1])
    dataset_items.set_caption(world.owner, items[4]["id"], "")

    result = preflight(world)
    error = refused(Invalid, create, world)

    assert result["can_launch"] is False
    assert blocking(result) == {("unreadable_image", items[1]["id"]), ("empty_caption", items[4]["id"])}
    assert result["estimate"] is None
    assert error.code == "preflight_failed"
    assert error.message == "The run cannot start. See the findings."
    assert {(finding["code"], finding["item_id"]) for finding in error.items} == blocking(result)
    assert runs.list_for(world.owner) == []
    assert dataset_versions.list_for(world.owner, world.dataset["id"]) == []


def test_too_few_images_block_the_launch(world):
    world.fill(CHARACTER.min_images - 1)

    assert blocking(preflight(world)) == {("too_few_images", None)}


def test_a_denoiser_the_family_refuses_is_a_blocking_finding(world):
    world.fill()
    world.catalogue.add("other", "diffusion_model", visible_to=(OWNER,))

    result = preflight(world, request={"models": {**MODELS, "denoiser": "other"}})

    assert blocking(result) == {("weights_refused", None)}
    assert str(world.catalogue.directory) not in json.dumps(result["findings"])


def test_a_core_version_not_validated_blocks_unless_an_administrator_forced_it(world, monkeypatch):
    world.fill()

    assert blocking(preflight(world, version="9.9.9")) == {("core_not_validated", None)}

    store_settings(monkeypatch, {"allowed_group": TRAINERS, "force_unvalidated_core": "true"})
    assert preflight(world, version="9.9.9")["can_launch"] is True


def test_a_server_without_a_graphics_card_blocks_the_launch(world, monkeypatch):
    world.fill()
    monkeypatch.setattr(gpu_guard, "free_mib", lambda: None)

    result = preflight(world)

    assert blocking(result) == {("no_gpu", None)}
    assert result["can_launch"] is False


def test_too_little_free_graphics_memory_is_left_to_the_launch_and_does_not_block_the_check(world, monkeypatch):
    world.fill()
    monkeypatch.setattr(gpu_guard, "free_mib", lambda: 1)

    assert preflight(world)["can_launch"] is True


def test_not_enough_free_disk_blocks_the_launch(world, monkeypatch):
    world.fill()
    monkeypatch.setattr(disk, "free_bytes", lambda path: 1)

    result = preflight(world)

    assert blocking(result) == {("not_enough_disk", None)}
    assert result["free_bytes"] == 1


@pytest.mark.parametrize("place", ["runs", "datasets"])
def test_a_run_over_the_disk_quota_of_the_plugin_blocks_the_launch_wherever_the_plugin_holds_its_files(world, monkeypatch, place):
    world.fill()
    store_settings(monkeypatch, {"allowed_group": TRAINERS, "disk_quota_gb": "1"})
    paths.roots().ensure()
    with open(getattr(paths.roots(), place) / "older.bin", "wb") as handle:
        handle.truncate(10**9)

    result = preflight(world)

    assert blocking(result) == {("over_disk_quota", None)}
    finding = next(finding for finding in result["findings"] if finding["code"] == "over_disk_quota")
    assert "GB" in finding["message"]
    assert str(paths.roots().runs.parent) not in finding["message"]


def test_a_run_over_the_disk_of_the_plan_of_the_user_blocks_the_check_and_the_launch(world, monkeypatch):
    world.fill()
    full = LimitStatus(kind=limits.DISK, limit=1, used=0)
    monkeypatch.setattr(core_limits, "limit_status", lambda user_id, kind: full if (user_id, kind) == (OWNER, limits.DISK) else LimitStatus(kind=kind))

    result = preflight(world)

    assert blocking(result) == {("over_plan_disk", None)}
    finding = next(finding for finding in result["findings"] if finding["code"] == "over_plan_disk")
    assert finding["detail"]["needed_bytes"] == result["estimate"]["total"]
    with pytest.raises(Invalid):
        create(world)


def test_a_created_run_keeps_its_delayed_start(world):
    world.fill()
    at = datetime(2026, 12, 21, 1, 30, tzinfo=UTC)

    run = planning.create(world.owner, app(VALIDATED), world.dataset["id"], REQUEST, start={"at": at, "idle_minutes": 15})

    assert (run["start_after"], run["idle_minutes"]) == (runs.stamp(at), 15)
    assert (create(world)["start_after"], create(world)["idle_minutes"]) == (None, None)


def test_warnings_alone_do_not_block_and_the_preflight_reports_options_and_estimate(world):
    world.fill()

    result = preflight(world)

    assert result["can_launch"] is True
    assert {finding["severity"] for finding in result["findings"]} == {"warning"}
    assert "few_images" in {finding["code"] for finding in result["findings"]}
    assert result["options"]["rank"] == CHARACTER.rank
    assert set(result["estimate"]) == ESTIMATE_PARTS
    assert result["estimate"]["total"] == sum(value for key, value in result["estimate"].items() if key != "total")
    assert result["free_bytes"] == PLENTY


@pytest.mark.parametrize("count, steps", [(COUNT, 900), (28, 1200)])
def test_a_check_without_options_takes_the_steps_for_the_number_of_images(world, count, steps):
    world.fill(count)

    assert preflight(world)["options"]["max_steps"] == steps


def test_a_launchable_request_creates_a_queued_run_on_the_frozen_version(world):
    world.fill()

    run = create(world, request={**REQUEST, "options": {"rank": 8, "max_steps": 600}})

    versions = dataset_versions.list_for(world.owner, world.dataset["id"])
    assert run["state"] == runs.QUEUED
    assert run["owner_user_id"] == OWNER
    assert [version["id"] for version in versions] == [run["dataset_version_id"]]
    assert (run["base_model_id"], run["base_model_sha256"]) == ("dit", SHAS["denoiser"])
    assert {role: entry["sha256"] for role, entry in run["config"]["weights"].items()} == SHAS
    assert run["config"]["lora"]["rank"] == 8
    assert run["config"]["training"]["max_steps"] == 600
    assert run["config"]["weights"]["denoiser"]["format"] == "int8_convrot"
    assert not [text for text in strings(run["config"]) if ABSOLUTE_PATH_PATTERN.match(text)]
    assert paths.run_dir(paths.roots(), run["id"]).is_dir()
    assert runs.find(run["id"]) == run


@pytest.mark.parametrize("options, steps", [({}, 50), ({"sample_quality": "fast"}, 25)])
def test_a_created_run_stores_the_sample_steps_of_the_quality_asked_the_faithful_ones_when_none_is(world, options, steps):
    world.fill()

    run = create(world, request={**REQUEST, "options": options})

    assert run["config"]["samples"]["steps"] == steps
    assert preflight(world, request={**REQUEST, "options": options})["options"]["sample_quality"] == options.get("sample_quality", "faithful")


def test_an_excluded_image_is_neither_checked_nor_trained_on(world):
    refs, items = world.fill(COUNT + 1)
    world.library.delete(refs[0])
    dataset_items.set_state(world.owner, items[0]["id"], "excluded")

    assert blocking(preflight(world)) == set()


def test_a_caption_that_holds_the_trigger_word_of_the_dataset_is_warned_about(world):
    _, items = world.fill()
    dataset_items.set_caption(world.owner, items[2]["id"], "zxq smiling")

    findings = preflight(world)["findings"]

    assert [finding["item_id"] for finding in findings if finding["code"] == "trigger_in_caption"] == [items[2]["id"]]


def test_a_caption_typed_by_hand_is_warned_about_for_its_words(world):
    _, items = world.fill()
    dataset_items.set_caption(world.owner, items[2]["id"], "masterpiece, a woman with freckles")

    checked = preflight(world)

    assert [(finding["code"], finding["item_id"], finding["detail"]["words"]) for finding in checked["findings"] if "words" in finding["detail"]] == [
        ("quality_words", items[2]["id"], ["masterpiece"]),
        ("permanent_traits", items[2]["id"], ["freckles"]),
    ]


def test_a_variant_that_holds_the_trigger_word_is_warned_about_with_its_number(world):
    _, items = world.fill()
    dataset_items.set_variants(world.owner, items[1]["id"], ["seated", "zxq walking"])

    findings = preflight(world)["findings"]

    assert [(finding["item_id"], finding["detail"]) for finding in findings if finding["code"] == "trigger_in_caption"] == [
        (items[1]["id"], {"variant": 2}),
    ]


def test_a_family_the_core_is_not_validated_for_blocks_the_launch(world, monkeypatch):
    world.fill()
    status = compat.training_status(app())
    monkeypatch.setattr(compat, "training_status", lambda served: replace(status, families=()))

    assert blocking(preflight(world)) == {("core_not_validated", None)}


def test_the_longest_run_the_administrator_set_goes_into_the_config(world, monkeypatch):
    world.fill()
    store_settings(monkeypatch, {"allowed_group": TRAINERS, "max_run_hours": "7"})

    assert create(world)["config"]["training"]["max_hours"] == 7


def test_a_card_too_small_for_a_base_model_says_so_in_the_offer_and_refuses_the_run(world, monkeypatch):
    world.fill()
    monkeypatch.setattr(gpu_guard, "total_mib", lambda: 4096)

    offered = offered_models(world, [MODELS["denoiser"]])["models"][0]
    error = refused(Invalid, create, world)

    assert (offered["memory_preset"], offered["needs"], error.code) == (None, None, "card_too_small")
    assert offered["refusal"] == error.message


def test_a_run_created_on_a_smaller_card_keeps_blocks_in_the_memory_of_the_server(world, monkeypatch):
    world.fill()
    monkeypatch.setattr(MossImageAdapter, "block_bytes", lambda adapter, path: [500 * 2**20] * 10)
    monkeypatch.setattr(gpu_guard, "total_mib", lambda: 10240)

    preset = create(world)["config"]["memory_preset"]

    assert (preset["offloaded_blocks"], preset["compile"], preset["measured"]["estimated"]) == (5, "off", True)


def test_a_base_model_in_a_format_without_a_measured_preset_is_refused_from_what_its_file_holds(world, monkeypatch):
    world.fill()
    preset = MossImageAdapter.memory_presets[0]
    unweighed = {name: value for name, value in preset["measured"].items() if name != "weights_mib"}
    monkeypatch.setattr(MossImageAdapter, "memory_presets", ({**preset, "measured": unweighed},))
    world.catalogue.add("full", "diffusion_model", build=moss_file, visible_to=(OWNER,))

    error = refused(Invalid, preflight, world, request={"models": {**MODELS, "denoiser": "full"}})

    assert error.code == "no_memory_preset"


@pytest.mark.parametrize("body", [{"models": MODELS}, {"models": MODELS, "family": None}, {"models": MODELS, "options": {}}])
def test_a_run_asked_through_the_routes_with_the_models_alone_is_planned_and_created(world, monkeypatch, body):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.plugin_api import get_current_active_user

    world.fill()
    served = FastAPI(version=VALIDATED)
    served.include_router(router)
    served.dependency_overrides[get_current_active_user] = lambda: world.owner
    client = TestClient(served)
    base = "/api/plugins/lora-trainer"

    report = client.post(f"{base}/datasets/{world.dataset['id']}/preflight", json=body)
    made = client.post(f"{base}/runs", json={**body, "dataset_id": world.dataset["id"]})

    assert (report.status_code, made.status_code) == (200, 200), (report.text, made.text)
    assert report.json()["data"]["can_launch"] is True
    assert made.json()["data"]["config"]["family"] == "moss_image"
    assert [run["id"] for run in runs.list_for(world.owner)] == [made.json()["data"]["id"]]


def test_a_second_identical_request_reuses_the_frozen_version(world):
    world.fill()

    first = create(world)
    second = create(world)

    assert first["id"] != second["id"]
    assert first["dataset_version_id"] == second["dataset_version_id"]
    assert len(dataset_versions.list_for(world.owner, world.dataset["id"])) == 1


def test_an_admin_cannot_plan_a_run_on_the_dataset_of_another_user(world):
    world.fill()

    for call in (preflight, create):
        assert refused(Forbidden, call, world, user=make_user(ADMIN, admin=True)).code == "not_the_owner"


def test_a_user_who_may_not_train_is_refused(world):
    world.fill()

    assert refused(Forbidden, create, world, user=make_user(OUTSIDER)).code == access.TRAINING_NOT_ALLOWED[0]


def test_an_unknown_family_is_refused(world):
    world.fill()

    assert refused(Invalid, preflight, world, request={**REQUEST, "family": "unheard_of"}).code == "invalid_family"


def test_a_bad_option_or_model_is_a_request_error_and_not_a_finding(world):
    world.fill()

    assert refused(Invalid, preflight, world, request={**REQUEST, "options": {"rank": 0}}).code == "invalid_option"
    assert refused(Invalid, preflight, world, request={"models": {**MODELS, "vae": "nothing"}}).code == "model_not_available"


def test_the_image_models_of_the_check_count_as_the_plugin_own_use_of_the_card(world, monkeypatch):
    from src.plugin_api import media

    seen = []
    monkeypatch.setattr(media, "embed_images", lambda paths: seen.append(gpu_guard.OWN) or distinct_vectors(paths))
    world.fill()
    preflight(world)

    assert seen == [1]
    assert gpu_guard.OWN == 0


def test_the_temporary_copies_are_gone_after_a_preflight_and_after_a_failure(world, monkeypatch):
    from src.plugin_api import media

    world.fill()
    preflight(world)
    assert scratch_entries() == []

    def broken(paths):
        raise RuntimeError("the embedder crashed")

    monkeypatch.setattr(media, "embed_images", broken)
    with pytest.raises(RuntimeError):
        preflight(world)
    assert scratch_entries() == []


def offered_models(world, asked, user=None, family=None, **companions):
    return base_models.offered(user or world.owner, {"model_ids": asked, "family": family, **companions})


def test_the_base_models_are_the_asked_files_the_family_can_train_with_their_format_and_memory_preset(world):
    world.catalogue.add("bf16", "diffusion_model", build=moss_file, visible_to=(OWNER,))
    world.catalogue.add("other", "diffusion_model", visible_to=(OWNER,))

    found = offered_models(world, ["other", "bf16", MODELS["text_encoder"], MODELS["denoiser"]])

    bf16, int8 = found["models"]
    assert found["family"] == "moss_image"
    assert (bf16["model_id"], bf16["format"], bf16["memory_preset"]) == ("bf16", "bf16", "moss-image-bf16")
    assert (bf16["needs"]["estimated"], bf16["needs"]["steps_per_second"]) == (True, None)
    assert [int8] == [
        {"model_id": MODELS["denoiser"], "family": "moss_image", "format": "int8_convrot", "single_file": False, "caption_style": "prose", "memory_preset": "moss-int8-12gb", "refusal": None, "note": None, "needs": INT8_NEEDS},
    ]


def test_the_needs_of_a_base_model_are_those_measured_for_its_memory_preset_and_the_free_memory_of_the_card_is_given(world):
    found = offered_models(world, [MODELS["denoiser"]])

    assert found["models"][0]["needs"] == {
        "vram_mib": 9854 - 740 + gpu_guard.HEADROOM_MIB,
        "ram_gb": 24,
        "text_encoder_on_cpu": True,
        "text_encoder_gpu_min_free_mib": 9200,
        "card_gb": 12,
        "steps_per_second": 0.391,
        "estimated": False,
        "preservation_slowdown": 2.28,
        "pixels": 1048576,
    }
    assert found["free_vram_mib"] == FREE_MIB


def test_the_text_encoders_and_vaes_asked_about_that_are_the_files_the_preset_of_the_family_recommends_are_named(world):
    world.catalogue.add("te-other", "text_encoder", "f" * 64, visible_to=(OWNER,))

    found = offered_models(world, [], text_encoder_ids=["te-other", MODELS["text_encoder"]], vae_ids=[MODELS["vae"]])

    assert found["companions"] == {
        "text_encoder": {"files": ["encoder.safetensors"], "recommended_ids": [MODELS["text_encoder"]]},
        "vae": {"files": ["ae.safetensors"], "recommended_ids": [MODELS["vae"]]},
    }


def test_without_text_encoders_or_vaes_asked_about_the_recommended_files_are_still_named(world):
    found = offered_models(world, [])

    assert found["companions"] == {
        "text_encoder": {"files": ["encoder.safetensors"], "recommended_ids": []},
        "vae": {"files": ["ae.safetensors"], "recommended_ids": []},
    }


def test_the_base_models_come_with_the_values_the_family_takes_for_the_options_that_are_choices(world):
    choices = offered_models(world, [])["choices"]

    assert choices == {"resolution": [512, 768, 1024], "scheduler": list(SCHEDULERS), "sample_quality": ["faithful", "fast"], "sample_side": [512, 768, 1024], "lora_kind": ["lora", "lokr"]}
    for name, values in choices.items():
        for value in values:
            assert preflight(world, request={**REQUEST, "options": {name: value}})["options"][name] == value


def test_the_base_models_come_with_the_sample_profiles_of_the_family(world):
    assert offered_models(world, [])["sample_profiles"] == {
        "faithful": {
            "steps": 50, "cfg": 3.0, "shift": 5.0,
            "measured": {"seconds_per_image": 163.0, "date": "2026-12-20", "card_gb": 12, "side": 1024},
        },
        "fast": {"steps": 25, "cfg": 3.0, "shift": 5.0},
    }


def test_the_base_models_add_a_speed_lora_profile_once_its_file_is_on_the_server(world, catalogue):  # noqa: F811
    turbo = get("moss_image").sample_profiles["turbo"]
    catalogue.add("turbo", "lora", turbo["speed_lora"]["sha256"])

    answer = offered_models(world, [])

    assert answer["sample_profiles"]["turbo"] == turbo
    assert "turbo_sft" not in answer["sample_profiles"]
    assert answer["choices"]["sample_quality"] == ["faithful", "fast", "turbo"]


def test_the_base_models_are_refused_to_a_user_who_may_not_train_and_for_an_unknown_family(world):
    asked = [MODELS["denoiser"]]

    assert refused(Forbidden, offered_models, world, asked, user=make_user(OUTSIDER)).code == access.TRAINING_NOT_ALLOWED[0]
    assert refused(Invalid, offered_models, world, asked, family="unheard_of").code == "invalid_family"


TIMED = {"anima": anima_file, "z_image": partial(z_image_file, dtype="I8"), "flux3_klein": partial(flux3_file, dtype="I8"), "sdxl": sdxl_file}
COMPUTED = {"qwen_image21": qwen_image21_file, "krea2": krea2_file, "ideogram4": ideogram_file}
TRAINING_LORA = get("minimax_h3_image").training_lora


@pytest.mark.parametrize("family", COMPUTED)
def test_a_family_kept_partly_in_ram_on_the_card_it_was_tried_on_is_offered_with_computed_memory(world, family):
    world.catalogue.add("new", "diffusion_model", "4" * 64, build=COMPUTED[family], visible_to=(OWNER,))

    (model,) = offered_models(world, ["new"])["models"]

    assert (model["family"], model["refusal"]) == (family, None)
    assert model["memory_preset"] == f"{family.replace('_', '-')}-{model['format']}"
    assert (model["needs"]["estimated"], model["needs"]["steps_per_second"], model["needs"]["pixels"]) == (True, None, 1048576)
    assert model["needs"]["vram_mib"] >= get(family).working_mib + gpu_guard.HEADROOM_MIB
    assert model["note"] == get(family).base_note and "base file" in model["note"]


def test_a_family_without_any_measure_is_offered_with_the_choice_of_its_file_as_its_only_note(world, monkeypatch):
    monkeypatch.setattr(type(get("krea2")), "offloaded_speeds", {})
    world.catalogue.add("new", "diffusion_model", "4" * 64, build=krea2_file, visible_to=(OWNER,))

    assert offered_models(world, ["new"])["models"][0]["note"] == get("krea2").base_note


@pytest.mark.parametrize("family", TIMED)
def test_a_measured_family_is_offered_with_its_measures_and_the_file_to_choose(world, family):
    kind = "checkpoint" if get(family).single_file else "diffusion_model"
    world.catalogue.add("new", kind, "4" * 64, build=TIMED[family], visible_to=(OWNER,))

    (model,) = offered_models(world, ["new"])["models"]

    assert (model["family"], model["refusal"], model["needs"]["estimated"]) == (family, None, False)
    assert model["needs"]["steps_per_second"] > 0
    assert model["note"] == get(family).base_note and "base file" in model["note"]


@pytest.mark.parametrize("family", COMPUTED)
def test_a_run_of_a_family_without_a_measured_preset_is_created_with_its_computed_memory_settings(world, family):
    world.catalogue.add("new", "diffusion_model", "4" * 64, build=COMPUTED[family], visible_to=(OWNER,))
    _, added = world.fill()
    for item in added:
        dataset_items.set_caption(world.owner, item["id"], '{"high_level_description": "a smile", "compositional_deconstruction": {"background": "a park"}}', style=get(family).caption_style)

    run = create(world, request={"models": {**MODELS, "denoiser": "new"}})

    preset = run["config"]["memory_preset"]
    assert run["config"]["family"] == family
    assert (preset["offloaded_blocks"], preset["compile"], preset["decode_on_cpu"], preset["text_encoder_on_cpu"]) == (0, "off", True, True)
    assert preset["measured"]["estimated"] is True and "steps_per_second" not in preset["measured"]
    assert "training_lora" not in run["config"]["training"]


@pytest.fixture
def h3(world):
    world.catalogue.add("h3", "diffusion_model", "4" * 64, build=minimax_h3_image_file, visible_to=(OWNER,))
    return world


def test_a_family_that_needs_a_training_lora_is_refused_by_name_until_the_file_is_on_the_server(h3):
    (missing,) = offered_models(h3, ["h3"])["models"]
    h3.catalogue.add("adapter", "lora", TRAINING_LORA["sha256"])
    (found,) = offered_models(h3, ["h3"])["models"]

    assert (missing["family"], missing["memory_preset"]) == ("minimax_h3_image", None)
    assert TRAINING_LORA["file"] in missing["refusal"]
    assert (found["memory_preset"], found["refusal"]) == ("minimax-h3-image-int8_convrot", None)


def test_a_run_of_a_family_that_needs_a_training_lora_carries_the_file_and_is_refused_without_it(h3):
    h3.fill()
    request = {"models": {**MODELS, "denoiser": "h3"}}

    error = refused(Invalid, create, h3, request=request)
    h3.catalogue.add("adapter", "lora", TRAINING_LORA["sha256"])
    run = create(h3, request=request)

    assert error.code == "training_lora_not_available" and TRAINING_LORA["file"] in error.message
    assert run["config"]["training"]["training_lora"] == {"model_id": "adapter", "sha256": TRAINING_LORA["sha256"], "strength": 1.0}
    assert run["config"]["samples"]["steps"] == 6
    assert run["config"]["dataset"]["caption_dropout"] == 0.0


def test_a_run_of_h3_image_at_2048_pixels_reserves_the_memory_of_that_size_and_the_page_is_told_it(h3):
    h3.fill()
    h3.catalogue.add("adapter", "lora", TRAINING_LORA["sha256"])
    request = {"models": {**MODELS, "denoiser": "h3"}}
    (model,) = offered_models(h3, ["h3"])["models"]

    usual = create(h3, request=request)["config"]
    also = create(h3, request={**request, "options": {"extra_resolutions": [2048]}})["config"]
    large = create(h3, request={**request, "options": {"resolution": 2048}})["config"]

    needs = [gpu_guard.preset_need_mib(config["memory_preset"]) for config in (usual, also, large)]
    assert needs == [model["needs"]["vram_mib"], *[model["needs"]["larger"][2048]["vram_mib"]] * 2]
    assert needs[0] < needs[2]
    assert large["buckets"]["area"] == 2048**2


def test_a_size_the_card_cannot_hold_leaves_the_others_offered(h3, monkeypatch):
    h3.catalogue.add("adapter", "lora", TRAINING_LORA["sha256"])
    monkeypatch.setattr(gpu_guard, "total_mib", lambda: 6144)

    (model,) = offered_models(h3, ["h3"])["models"]

    assert model["refusal"] is None and model["needs"]["vram_mib"] > 0
    assert model["needs"]["larger"] == {2048: None}


TWIN_BYTES = b"twin weights"
TWIN_PROFILES = {"only": {"steps": 8, "cfg": 1.0, "shift": 3.0}}


class TwinAdapter(MossImageAdapter):
    family = "twin"
    label = "Twin"
    sample_profiles = TWIN_PROFILES
    resolutions = (512,)
    formats = ("twin_format",)
    memory_presets = ({**MossImageAdapter.memory_presets[0], "id": "twin-12gb", "format": "twin_format"},)
    preset_fields = {}

    def layout(self, path):
        if path.read_bytes() != TWIN_BYTES:
            raise ValueError("not a twin file")
        return Layout("twin_format", ())


def twin_file(path):
    path.write_bytes(TWIN_BYTES)


@pytest.fixture
def twin(world, monkeypatch):
    monkeypatch.setattr(families, "FAMILIES", ("moss_image", "twin"))
    monkeypatch.setitem(families._INSTANCES, "twin", TwinAdapter())
    world.catalogue.add("twin-dit", "diffusion_model", "4" * 64, build=twin_file, visible_to=(OWNER,))
    return world


def test_with_two_families_the_base_models_are_the_files_of_either_each_named_with_the_family_that_reads_it(twin):
    found = offered_models(twin, ["twin-dit", "other", MODELS["denoiser"]])

    assert [(model["model_id"], model["family"], model["memory_preset"]) for model in found["models"]] == [
        ("twin-dit", "twin", "twin-12gb"), (MODELS["denoiser"], "moss_image", "moss-int8-12gb"),
    ]
    assert found["families"] == [{"id": "moss_image", "label": "MOSS-Image"}, {"id": "twin", "label": "Twin"}]


def test_with_two_families_and_none_asked_the_options_are_those_of_the_family_of_the_first_base_model_offered(twin):
    assert offered_models(twin, ["twin-dit", MODELS["denoiser"]])["family"] == "twin"
    assert offered_models(twin, [MODELS["denoiser"], "twin-dit"])["family"] == "moss_image"
    assert offered_models(twin, [])["family"] == "moss_image"


def test_with_two_families_the_family_asked_gives_its_own_options_profiles_and_companions(twin):
    found = offered_models(twin, [MODELS["denoiser"]], family="twin", text_encoder_ids=[MODELS["text_encoder"]])

    assert found["family"] == "twin"
    assert found["choices"]["resolution"] == [512]
    assert found["sample_profiles"] == TWIN_PROFILES
    assert found["companions"] == {}
    assert found["models"][0]["family"] == "moss_image"


def test_with_two_families_a_run_asked_without_a_family_is_planned_for_the_family_that_reads_its_base_model(twin, monkeypatch):
    monkeypatch.setitem(compat.VALIDATED_CORE_VERSIONS, "twin", (VALIDATED,))
    twin.fill()
    asked = {"models": {**MODELS, "denoiser": "twin-dit"}}

    report = preflight(twin, request=asked)

    assert report["can_launch"], report["findings"]
    assert report["options"]["resolution"] == 512
    assert create(twin, request=asked)["config"]["family"] == "twin"


def test_with_two_families_a_base_model_no_family_reads_is_a_blocking_finding_and_not_a_request_error(twin):
    twin.catalogue.add("junk", "diffusion_model", "5" * 64, visible_to=(OWNER,))
    twin.fill()

    report = preflight(twin, request={"models": {**MODELS, "denoiser": "junk"}})

    assert not report["can_launch"]
    assert "weights_refused" in [finding["code"] for finding in report["findings"]]


def test_with_two_families_a_base_model_of_another_family_than_the_one_asked_is_a_blocking_finding(twin):
    twin.fill()

    report = preflight(twin, request={"models": {**MODELS, "denoiser": "twin-dit"}, "family": "moss_image"})

    assert not report["can_launch"]
    assert "weights_refused" in [finding["code"] for finding in report["findings"]]


class TaggedTwinAdapter(TwinAdapter):
    caption_style = "tags"


def test_a_family_that_reads_tag_captions_checks_and_freezes_the_tag_captions_of_the_dataset(twin, monkeypatch):
    monkeypatch.setitem(families._INSTANCES, "twin", TaggedTwinAdapter())
    monkeypatch.setitem(compat.VALIDATED_CORE_VERSIONS, "twin", (VALIDATED,))
    _, added = twin.fill()
    asked = {"models": {**MODELS, "denoiser": "twin-dit"}}

    blocked = preflight(twin, request=asked)

    assert not blocked["can_launch"]
    assert {code for code, item_id in blocking(blocked) if item_id} == {"empty_caption"}
    for number, item in enumerate(added):
        dataset_items.set_caption(twin.owner, item["id"], f"1girl, solo, blue eyes, masterpiece, park, upper body, tag{number}", style="tags")
        dataset_items.set_variants(twin.owner, item["id"], ["zxq in prose"])
    checked = preflight(twin, request=asked)

    run = create(twin, request=asked)

    folder = paths.version_dir(paths.roots(), twin.dataset["id"], run["dataset_version_id"])
    written = json.loads((folder / dataset_versions.CAPTIONS_FILE).read_text(encoding="utf-8"))
    assert [entry["caption"] for entry in written["items"]] == [
        f"1girl, solo, blue eyes, masterpiece, park, upper body, tag{number}" for number in range(len(added))
    ]
    assert checked["caption_style"] == "tags"
    assert not {"similar_captions", "captions_alike", "trigger_in_caption", "quality_words", "permanent_traits"} & {finding["code"] for finding in checked["findings"]}


class OfferedSdxl(SdxlAdapter):
    memory_presets = ({**MossImageAdapter.memory_presets[0], "id": "sdxl-12gb", "format": "fp16"},)


@pytest.fixture
def sdxl(world, monkeypatch):
    monkeypatch.setattr(families, "FAMILIES", ("moss_image", "sdxl"))
    monkeypatch.setitem(families._INSTANCES, "sdxl", OfferedSdxl())
    monkeypatch.setitem(compat.VALIDATED_CORE_VERSIONS, "sdxl", (VALIDATED,))
    world.catalogue.add("whole", "checkpoint", "4" * 64, build=sdxl_file, visible_to=(OWNER,))
    world.fill()
    return world


def test_a_checkpoint_is_offered_as_a_single_file_only_to_a_family_that_trains_on_one(sdxl):
    sdxl.catalogue.add("moss-as-checkpoint", "checkpoint", build=int8_file, visible_to=(OWNER,))
    sdxl.catalogue.add("sdxl-as-dit", "diffusion_model", build=sdxl_file, visible_to=(OWNER,))

    found = offered_models(sdxl, ["whole", "moss-as-checkpoint", "sdxl-as-dit", MODELS["denoiser"]])

    assert [(model["model_id"], model["family"], model["single_file"]) for model in found["models"]] == [
        ("whole", "sdxl", True), (MODELS["denoiser"], "moss_image", False),
    ]


def test_a_run_planned_with_a_checkpoint_alone_takes_its_text_encoder_and_vae_from_it(sdxl):
    asked = {"models": {"denoiser": "whole"}}

    report = preflight(sdxl, request=asked)
    run = create(sdxl, request=asked)

    assert report["can_launch"], report["findings"]
    assert (run["config"]["family"], run["base_model_id"]) == ("sdxl", "whole")
    assert {role: entry["model_id"] for role, entry in run["config"]["weights"].items()} == dict.fromkeys(MODELS, "whole")


@pytest.mark.parametrize("asked, reason", [
    ({"models": {"denoiser": "whole"}, "family": "moss_image"}, "MOSS-Image does not train on a checkpoint file"),
    ({"models": MODELS, "family": "sdxl"}, "SDXL trains on one checkpoint file that holds its text encoder and its VAE"),
])
def test_a_family_asked_for_a_base_model_of_the_other_kind_is_a_blocking_finding(sdxl, asked, reason):
    report = preflight(sdxl, request=asked)

    assert [finding["message"] for finding in report["findings"] if finding["severity"] == "blocking"] == [f"The base model cannot be trained on: {reason}"]


def test_captions_written_for_another_type_give_one_warning_until_they_are_kept(world):
    _, items = world.fill()
    datasets.update(world.owner, world.dataset["id"], recipe="style")
    dataset_items.set_caption(world.owner, items[0]["id"], "a woman smiling at the camera")

    [finding] = [found for found in preflight(world)["findings"] if found["code"] == "captions_of_another_type"]

    assert (finding["severity"], finding["detail"]) == ("warning", {"count": COUNT - 1})
    assert "Character, not Style" in finding["message"]
    caption_types.keep(world.dataset["id"])
    assert "captions_of_another_type" not in {found["code"] for found in preflight(world)["findings"]}
