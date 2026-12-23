import hashlib
import shutil

import pytest
from backend import checkpoints, merge, paths, planning, purge, run_config, runs, source
from backend.errors import Conflict, Invalid, NotFound
from engine.checkpoint import LORA_FILE
from engine.config import load_config
from engine.export import save_lora

from .dataset_support import ADMIN, OTHER, OWNER, make_user
from .result_support import checkpoint_path, lora_state
from .run_support import walk
from .test_planning import REQUEST, app, create, preflight, refused, world  # noqa: F401
from .test_routes_runs import data, published, site, stops  # noqa: F401
from .weight_support import catalogue  # noqa: F401

STEP = 200
OTHER_SHA = "9" * 64
SHAPE = {"rank": 8, "alpha": 4.0}


def checkpoint(run, step=STEP):
    folder = paths.run_folder(run["id"]) / checkpoint_path(step)
    folder.mkdir(parents=True)
    save_lora(folder / LORA_FILE, lora_state(), {})
    runs.absorb(run["id"], events_offset=0, checkpoints=[(step, checkpoint_path(step))])
    return next(row for row in runs.checkpoints_of(run["id"]) if row["step"] == step)


@pytest.fixture
def origin(world):  # noqa: F811
    world.fill()
    run = create(world, request={**REQUEST, "options": {**SHAPE, "max_steps": 600}})
    walk(run, runs.TRAINING)
    row = checkpoint(run)
    runs.transition(run["id"], runs.SELECTING)
    return run, row


def asked(origin, options=None, **changes):
    run, row = origin
    return {**REQUEST, "options": options or {}, "start_from": {"run_id": run["id"], "checkpoint_id": row["id"], **changes}}


def change(run, column, value):
    from src.plugin_api import db

    with db.get_cursor() as cursor:
        cursor.execute(f"UPDATE {runs.TABLE} SET {column} = ? WHERE id = ?", (value, run["id"]))


def folders():
    return {path.name for path in paths.roots().runs.iterdir()}


def test_a_run_started_from_a_checkpoint_takes_its_shape_notes_its_origin_and_keeps_its_own_copy_of_the_file(world, origin):  # noqa: F811
    run, row = origin
    file = paths.run_folder(run["id"]) / row["path"] / LORA_FILE
    content = file.read_bytes()

    started = create(world, request=asked(origin))

    lora = started["config"]["lora"]
    assert {name: lora[name] for name in SHAPE} == SHAPE
    assert lora["init"] == {"run_id": run["id"], "step": STEP, "sha256": hashlib.sha256(content).hexdigest()}
    shutil.rmtree(paths.run_folder(run["id"]))
    folder = paths.run_folder(started["id"])
    run_config.write(started, folder)
    init = load_config(folder / run_config.CONFIG_FILE).lora.init
    assert (init.path, folder.joinpath(run_config.INIT_FILE).read_bytes()) == (str(folder / run_config.INIT_FILE), content)


def test_a_run_started_from_a_lora_warms_up_unless_its_schedule_is_chosen(world, origin):  # noqa: F811
    def schedule(**options):
        settled = preflight(world, request=asked(origin, options))["options"]
        return settled["scheduler"], settled["warmup_steps"]

    assert schedule() == (source.WARMUP_SCHEDULER, source.WARMUP_STEPS)
    assert schedule(max_steps=20) == (source.WARMUP_SCHEDULER, 20)
    assert schedule(scheduler="cosine") == ("cosine", 0)
    assert schedule(scheduler="constant", warmup_steps=0) == ("constant", 0)


@pytest.mark.parametrize("option, value", [("rank", 16), ("alpha", 8), ("lora_kind", "lokr")])
def test_a_shape_other_than_the_one_of_the_lora_is_refused_with_the_shape_it_has(world, origin, option, value):  # noqa: F811
    error = refused(Invalid, preflight, world, request=asked(origin, {option: value}))

    assert (error.code, error.items) == ("invalid_option", (option,))
    assert str({**SHAPE, "lora_kind": "lora"}[option]) in error.message


def test_the_check_counts_the_copy_of_the_lora_in_the_disk_space(world, origin):  # noqa: F811
    same = {**SHAPE, "max_steps": 600, "seed": 1, "scheduler": "constant"}
    alone = preflight(world, request={**REQUEST, "options": same})["estimate"]["total"]

    assert preflight(world, request=asked(origin, same))["estimate"]["total"] > alone


def test_a_lora_trained_on_another_base_model_or_family_is_refused(world, origin):  # noqa: F811
    change(origin[0], "base_model_sha256", OTHER_SHA)

    assert refused(Invalid, preflight, world, request=asked(origin)).code == source.OTHER_BASE[0]


def test_a_lora_of_another_family_is_refused(world, origin):  # noqa: F811
    from backend.dataset_items import canonical_json

    change(origin[0], "config", canonical_json({**origin[0]["config"], "family": "other"}))

    assert refused(Invalid, preflight, world, request=asked(origin)).code == source.OTHER_BASE[0]


def test_only_a_checkpoint_of_a_run_of_the_user_can_be_the_start(world, origin):  # noqa: F811
    unknown = origin[1]["id"][:-1] + ("0" if origin[1]["id"][-1] != "0" else "1")
    assert refused(NotFound, preflight, world, request=asked(origin, checkpoint_id=unknown)).code == source.NOT_FOUND[0]

    change(origin[0], "owner_user_id", OTHER)
    assert refused(NotFound, preflight, world, request=asked(origin)).code == source.NOT_FOUND[0]


def test_a_run_still_going_or_cleaned_up_cannot_be_the_start(world, origin):  # noqa: F811
    run, row = origin
    change(run, "state", runs.TRAINING)
    assert refused(Conflict, create, world, request=asked(origin)).code == source.NOT_FINISHED[0]

    change(run, "state", runs.SELECTING)
    (paths.run_folder(run["id"]) / row["path"] / LORA_FILE).unlink()
    assert refused(Conflict, create, world, request=asked(origin)).code == source.FILE_GONE[0]


def test_a_run_whose_lora_could_not_be_copied_is_not_created(world, origin, monkeypatch):  # noqa: F811
    before, known = folders(), len(runs.owned_by(OWNER))

    copyfile = shutil.copyfile

    def full(origin_path, target):
        if target.name == run_config.INIT_FILE:
            target.write_bytes(b"half")
            raise OSError("no space left")
        return copyfile(origin_path, target)

    monkeypatch.setattr(source.shutil, "copyfile", full)
    with pytest.raises(OSError):
        create(world, request=asked(origin))

    assert (folders(), len(runs.owned_by(OWNER))) == (before, known)


def test_the_cleanup_of_a_run_removes_its_copy_of_the_lora_it_started_from(world, origin):  # noqa: F811
    started = create(world, request=asked(origin))
    copy = paths.run_folder(started["id"]) / run_config.INIT_FILE
    size = copy.stat().st_size
    runs.transition(started["id"], runs.CANCELLED)

    assert purge.purge(world.owner, started["id"]) == {"bytes": size}
    assert not copy.exists()


def test_the_loras_offered_are_the_checkpoints_still_there_of_the_finished_runs_of_the_user(world, origin, site):  # noqa: F811
    run, row = origin
    create(world)
    dropped = checkpoint(run, STEP * 2)
    shutil.rmtree(paths.run_folder(run["id"]) / dropped["path"])

    warmup = {"scheduler": source.WARMUP_SCHEDULER, "warmup_steps": source.WARMUP_STEPS}
    assert data(site().get("/api/plugins/lora-trainer/sources")) == [{
        "run_id": run["id"], "dataset": "Portraits", "base_model_id": "dit", "finished_at": runs.find(run["id"])["updated_at"],
        "options": {**SHAPE, "lora_kind": "lora", **warmup}, "checkpoints": [{"id": row["id"], "step": STEP, "merged": False}],
    }]
    assert data(site(ADMIN).get("/api/plugins/lora-trainer/sources")) == []


def test_a_merged_checkpoint_can_be_the_start(world, origin):  # noqa: F811
    run, _row = origin
    checkpoint(run, STEP * 2)
    merge.ensure(run["id"])
    merged = next(row for row in runs.checkpoints_of(run["id"]) if checkpoints.is_merged(row))

    assert create(world, request=asked((run, merged)))["config"]["lora"]["init"]["step"] == STEP * 2
    assert [entry["merged"] for entry in source.offered(world.owner)[0]["checkpoints"]].count(True) == 1


def test_a_run_through_the_routes_can_start_from_a_lora(world, origin, site, monkeypatch):  # noqa: F811
    monkeypatch.setattr(planning.compat, "core_version", lambda _app: app().version)
    view = data(site().post("/api/plugins/lora-trainer/runs", json={**asked(origin), "dataset_id": world.dataset["id"]}))

    assert view["config"]["lora"]["init"]["run_id"] == origin[0]["id"]
