import hashlib
import os
import stat
import threading
from pathlib import Path

import pytest
import torch
from backend import PLUGIN_VERSION, checkpoints, dataset_items, export, merge, run_config, runs
from backend.errors import Conflict, Invalid, NotFound
from engine.checkpoint import LORA_FILE
from engine.config import ABSOLUTE_PATH_PATTERN, load_config
from engine.export import read_lora
from engine.families import get

from .dataset_support import ADMIN, OTHER, OWNER, make_user
from .result_support import checkpoint_path, finished, lora_state  # noqa: F401
from .weight_support import catalogue  # noqa: F401

MODEL_ID = "lora-model-1"
NAME = "My-Portrait"
FAMILY = "moss_image"
FIRST_FILE = f"{NAME}-{FAMILY}-v1.safetensors"
STEP = 200
OTHER_STEP = 100
SECOND_NAME = "Second"
SECOND_MODEL_ID = "lora-model-2"
SECOND_FILE = f"{SECOND_NAME}-{FAMILY}-v1.safetensors"
TRIGGER = "zxq"
WAIT = 5
ADDED_KEYS = {"dataset.version_id", "dataset.fingerprint", "lora_trainer.version", "lora_trainer.config_sha256", "lora_trainer.step"}
FOLDER_MODE = 0o750
READ_ONLY = 0o555
OPEN = 0o755


class FakeModels:
    def __init__(self, folder):
        self.folder = folder
        self.types = []
        self.indexed = []
        self.updated = []
        self.outcome = {"model_id": MODEL_ID}
        self.index_error = None
        self.update_error = None
        self.gate = None

    def write_dir(self, model_type):
        self.types.append(model_type)
        return self.folder

    def index(self, path, user_id=None):
        self.indexed.append((Path(path), user_id, Path(path).is_file()))
        if self.gate is not None:
            self.gate()
        if self.index_error is not None:
            raise self.index_error
        return self.outcome

    def update(self, model_id, values):
        if self.update_error is not None:
            raise self.update_error
        self.updated.append((model_id, values))
        return values


@pytest.fixture
def models(tmp_path, monkeypatch):
    from src.plugin_api import models as core_models

    folder = tmp_path / "model-roots" / "loras"
    folder.mkdir(parents=True)
    fake = FakeModels(folder)
    monkeypatch.setattr(core_models, "model_write_dir", fake.write_dir)
    monkeypatch.setattr(core_models, "index_model_file", fake.index)
    monkeypatch.setattr(core_models, "update_model_metadata", fake.update)
    return fake


@pytest.fixture
def world(finished, models):
    return finished()


def run_export(world, name=NAME, user_id=OWNER, step=STEP):
    return export.export(make_user(user_id, admin=user_id == ADMIN), world.run["id"], world.checkpoints[step]["id"], name)


def checkpoint_bytes(world):
    return {step: (world.folder / checkpoint_path(step) / LORA_FILE).read_bytes() for step in world.checkpoints}


def state(world):
    return runs.find(world.run["id"])["state"]


def refusal(kind, world, **options):
    with pytest.raises(kind) as caught:
        run_export(world, **options)
    return caught.value


def test_an_export_writes_the_checkpoint_to_the_model_folder_indexes_it_and_finishes_the_run(world, models):
    result = run_export(world)

    target = models.folder / FIRST_FILE
    assert (result["file"], result["base_model_tagged"]) == (FIRST_FILE, False)
    assert (result["state"], result["chosen_checkpoint_id"], result["output_model_id"]) == (
        runs.DONE, world.checkpoints[STEP]["id"], MODEL_ID,
    )
    assert runs.find(world.run["id"]) == {key: value for key, value in result.items() if key not in ("file", "base_model_tagged")}
    assert models.types == ["lora"]
    assert models.indexed == [(target, OWNER, True)]
    assert models.updated == [(MODEL_ID, {"triggers": [TRIGGER]})]
    state_written, _ = read_lora(target)
    assert set(state_written) == set(lora_state())
    assert all(torch.equal(state_written[key], tensor) for key, tensor in lora_state().items())
    assert sorted(os.listdir(models.folder)) == [FIRST_FILE]


def test_the_exported_metadata_has_the_family_keys_the_run_keys_and_no_path_or_user(world, models):
    run_export(world)

    _, metadata = read_lora(models.folder / FIRST_FILE)
    config = load_config(world.folder / run_config.CONFIG_FILE)
    family_keys = get(FAMILY).export_metadata(config)
    assert set(metadata) == set(family_keys) | ADDED_KEYS
    assert all(isinstance(value, str) for value in metadata.values())
    assert not any(ABSOLUTE_PATH_PATTERN.match(value) or "/" in value or "\\" in value for value in metadata.values())
    assert not any(OWNER in value or make_user(OWNER).username in value for value in metadata.values())
    assert metadata["dataset.version_id"] == world.version["id"]
    assert metadata["dataset.fingerprint"] == world.version["fingerprint"]
    assert metadata["lora_trainer.version"] == PLUGIN_VERSION
    assert metadata["lora_trainer.config_sha256"] == hashlib.sha256(
        dataset_items.canonical_json(world.run["config"]).encode("utf-8"),
    ).hexdigest()
    assert metadata["lora_trainer.step"] == str(STEP)
    assert metadata["dataset.trigger"] == TRIGGER


def test_an_exported_merged_checkpoint_names_the_steps_it_was_merged_from(world, models):
    merge.ensure(world.run["id"])
    merged = next(row for row in runs.checkpoints_of(world.run["id"]) if checkpoints.is_merged(row))

    export.export(make_user(OWNER), world.run["id"], merged["id"], NAME)

    state_written, metadata = read_lora(models.folder / FIRST_FILE)
    assert set(metadata) == set(get(FAMILY).export_metadata(load_config(world.folder / run_config.CONFIG_FILE))) | ADDED_KEYS | {
        "lora_trainer.merged_steps",
    }
    assert (metadata["lora_trainer.step"], metadata["lora_trainer.merged_steps"]) == (str(STEP), "100,200")
    assert all(torch.equal(state_written[key], tensor) for key, tensor in lora_state().items())


@pytest.mark.parametrize(("existing", "expected"), [
    ((1,), 2),
    ((1, 3), 2),
    ((2,), 1),
])
def test_the_file_takes_the_smallest_version_number_not_yet_used(world, models, existing, expected):
    for number in existing:
        (models.folder / f"{NAME}-{FAMILY}-v{number}.safetensors").write_bytes(b"older")

    assert run_export(world)["file"] == f"{NAME}-{FAMILY}-v{expected}.safetensors"
    assert all((models.folder / f"{NAME}-{FAMILY}-v{number}.safetensors").read_bytes() == b"older" for number in existing)


@pytest.mark.parametrize(("name", "expected"), [
    ("My portrait!", "My-portrait"),
    ("  zxq_v2  ", "zxq_v2"),
    ("../../etc/passwd", "etc-passwd"),
    ("Élodie", "lodie"),
    ("a" * 64, "a" * 64),
])
def test_the_name_keeps_letters_digits_dashes_and_underscores_and_turns_the_rest_into_dashes(world, name, expected):
    assert run_export(world, name=name)["file"] == f"{expected}-{FAMILY}-v1.safetensors"


@pytest.mark.parametrize("name", ["", "   ", "!!!", "a" * 65])
def test_a_name_that_is_empty_once_cleaned_or_too_long_is_refused_and_the_run_waits(world, models, name):
    refused = refusal(Invalid, world, name=name)

    assert refused.code == "invalid_name"
    assert state(world) == runs.SELECTING
    assert os.listdir(models.folder) == [] and models.indexed == []


@pytest.mark.parametrize("target", [runs.EXPORTING, runs.CANCELLED])
def test_a_run_that_is_not_selecting_cannot_be_exported(world, models, target):
    runs.transition(world.run["id"], target)

    assert refusal(Conflict, world).code == "run_not_selecting"
    assert state(world) == target
    assert os.listdir(models.folder) == []


def test_an_exported_run_exports_another_checkpoint_and_points_the_run_at_the_new_file(world, models):
    first = run_export(world)
    runs.load_tested(world.run["id"], "generation-1")
    models.outcome = {"model_id": SECOND_MODEL_ID}

    second = run_export(world, name=SECOND_NAME, step=OTHER_STEP)

    assert (second["state"], second["chosen_checkpoint_id"], second["output_model_id"], second["file"]) == (
        runs.DONE, world.checkpoints[OTHER_STEP]["id"], SECOND_MODEL_ID, SECOND_FILE,
    )
    assert second["load_test_generation_id"] is None
    assert second["finished_at"] == first["finished_at"]
    assert sorted(os.listdir(models.folder)) == sorted([FIRST_FILE, SECOND_FILE])
    assert [indexed[0].name for indexed in models.indexed] == [FIRST_FILE, SECOND_FILE]


def test_a_second_export_under_the_same_name_takes_the_next_version(world, models):
    run_export(world)

    assert run_export(world, step=OTHER_STEP)["file"] == f"{NAME}-{FAMILY}-v2.safetensors"


def test_a_failed_second_export_leaves_the_run_on_its_first_export(world, models):
    first = run_export(world)
    runs.load_tested(world.run["id"], "generation-1")
    models.index_error = RuntimeError("database is locked")

    assert refusal(Conflict, world, name=SECOND_NAME, step=OTHER_STEP).code == "model_not_indexed"

    kept = runs.find(world.run["id"])
    assert (kept["state"], kept["chosen_checkpoint_id"], kept["output_model_id"]) == (runs.DONE, first["chosen_checkpoint_id"], MODEL_ID)
    assert kept["load_test_generation_id"] == "generation-1"
    assert sorted(os.listdir(models.folder)) == [FIRST_FILE]


def test_a_checkpoint_removed_by_the_cleanup_cannot_be_exported_after_the_first_export(world, models):
    run_export(world)
    (world.folder / checkpoint_path(OTHER_STEP) / LORA_FILE).unlink()

    assert refusal(Conflict, world, step=OTHER_STEP).code == "checkpoint_file_missing"
    assert state(world) == runs.DONE


def test_another_user_cannot_export_a_run_and_an_admin_exports_it_for_its_owner(world, models):
    assert refusal(NotFound, world, user_id=OTHER).code == "run_not_found"
    assert state(world) == runs.SELECTING

    run_export(world, user_id=ADMIN)

    assert models.indexed[0][1] == OWNER


def test_a_checkpoint_of_another_run_or_unknown_is_not_found(world, finished):
    other = finished(owner=OTHER)

    for checkpoint_id in (other.checkpoints[STEP]["id"], "unknown"):
        with pytest.raises(NotFound) as refused:
            export.export(make_user(OWNER), world.run["id"], checkpoint_id, NAME)
        assert refused.value.code == "checkpoint_not_found"
    assert state(world) == runs.SELECTING


def test_a_checkpoint_whose_file_is_gone_cannot_be_exported(world, models):
    (world.folder / checkpoint_path(STEP) / LORA_FILE).unlink()

    assert refusal(Conflict, world).code == "checkpoint_file_missing"
    assert state(world) == runs.SELECTING
    assert os.listdir(models.folder) == []


def test_a_run_whose_config_cannot_be_read_cannot_be_exported(world, models):
    (world.folder / run_config.CONFIG_FILE).unlink()

    refused = refusal(Conflict, world)

    assert refused.code == "run_config_unreadable"
    assert str(world.folder) not in refused.message
    assert state(world) == runs.SELECTING


def chmod_takes_effect(folder):
    probe = folder / "probe"
    try:
        probe.write_bytes(b"")
    except OSError:
        return True
    probe.unlink()
    return False


@pytest.mark.skipif(os.name != "posix", reason="folder modes are POSIX only")
def test_a_read_only_model_folder_is_refused_by_name_and_the_run_and_checkpoint_stay_as_they_were(world, models):
    before = checkpoint_bytes(world)
    models.folder.chmod(READ_ONLY)
    try:
        if not chmod_takes_effect(models.folder):
            pytest.skip("this user writes into read-only folders")
        refused = refusal(Invalid, world)
        listed = os.listdir(models.folder)
    finally:
        models.folder.chmod(OPEN)

    assert refused.code == "model_folder_not_writable"
    assert models.folder.name in refused.message and str(models.folder.parent) not in refused.message
    assert listed == []
    assert checkpoint_bytes(world) == before
    assert state(world) == runs.SELECTING
    assert models.indexed == []


def test_a_missing_model_folder_is_refused_and_the_run_waits(world, models):
    models.folder.rmdir()

    refused = refusal(Invalid, world)

    assert refused.code == "model_folder_not_writable"
    assert models.folder.name in refused.message and str(models.folder.parent) not in refused.message
    assert state(world) == runs.SELECTING


@pytest.mark.skipif(os.name != "posix", reason="file modes are POSIX only")
def test_the_exported_file_has_the_mode_of_the_model_folder_without_execute_bits(world, models):
    models.folder.chmod(FOLDER_MODE)

    run_export(world)

    assert stat.S_IMODE((models.folder / FIRST_FILE).stat().st_mode) == FOLDER_MODE & ~0o111


@pytest.mark.parametrize("failure", ["refused", "crashed", "no_id"])
def test_a_failed_indexing_removes_the_exported_file_and_the_run_waits(world, models, failure):
    if failure == "refused":
        models.index_error = ValueError("'x' is not inside a model folder")
    elif failure == "crashed":
        models.index_error = RuntimeError("database is locked")
    else:
        models.outcome = {}
    before = checkpoint_bytes(world)

    refused = refusal(Conflict, world)

    assert refused.code == "model_not_indexed"
    assert models.indexed[0][2] is True
    assert os.listdir(models.folder) == []
    assert checkpoint_bytes(world) == before
    assert runs.find(world.run["id"])["state"] == runs.SELECTING
    assert runs.find(world.run["id"])["output_model_id"] is None


def test_trigger_words_the_server_could_not_store_do_not_undo_the_export(world, models):
    models.update_error = RuntimeError("database is locked")

    done = run_export(world)

    assert (done["state"], done["output_model_id"]) == (runs.DONE, MODEL_ID)
    assert os.listdir(models.folder) == [FIRST_FILE]


class ModelRootError(Exception):
    pass


class RootReadOnlyError(ModelRootError):
    pass


def test_a_model_root_the_server_reports_as_unusable_is_refused_with_what_the_server_said(world, models, monkeypatch):
    from src.plugin_api import models as core_models

    def unusable(model_type):
        raise RootReadOnlyError("Root 'nas' is read-only")

    monkeypatch.setattr(core_models, "model_write_dir", unusable)

    refused = refusal(Invalid, world)

    assert refused.code == "model_folder_not_writable" and "Root 'nas' is read-only" in refused.message
    assert state(world) == runs.SELECTING and models.indexed == []


def test_another_failure_of_the_server_while_it_names_its_model_folder_is_not_shown_and_the_run_waits(world, models, monkeypatch):
    from src.plugin_api import models as core_models

    def broken(model_type):
        raise RuntimeError("/srv/secret is on fire")

    monkeypatch.setattr(core_models, "model_write_dir", broken)

    with pytest.raises(RuntimeError):
        run_export(world)

    assert state(world) == runs.SELECTING


def test_a_checkpoint_that_cannot_be_read_is_refused_before_anything_is_written(world, models):
    (world.folder / checkpoint_path(STEP) / LORA_FILE).write_bytes(b"not a model file")

    refused = refusal(Conflict, world)

    assert refused.code == "checkpoint_unreadable"
    assert os.listdir(models.folder) == [] and state(world) == runs.SELECTING


def test_a_file_already_known_to_the_models_is_exported_under_the_known_model(world, models):
    models.outcome = {"duplicate_of": {"id": "older-model"}}

    assert run_export(world)["output_model_id"] == "older-model"
    assert models.updated == [("older-model", {"triggers": [TRIGGER]})]


def test_a_second_export_of_the_same_run_while_the_first_runs_is_a_conflict(world, models):
    entered, release, results = threading.Event(), threading.Event(), []

    def hold():
        entered.set()
        release.wait(WAIT)

    models.gate = hold
    first = threading.Thread(target=lambda: results.append(run_export(world)))
    first.start()
    try:
        assert entered.wait(WAIT)
        assert state(world) == runs.EXPORTING
        assert refusal(Conflict, world, name="Other").code == "run_not_selecting"
    finally:
        release.set()
        first.join(WAIT)

    assert [result["state"] for result in results] == [runs.DONE]
    assert sorted(os.listdir(models.folder)) == [FIRST_FILE]
