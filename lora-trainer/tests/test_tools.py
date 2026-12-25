import asyncio
import json

from types import SimpleNamespace

import pytest
from backend import datasets, planning, routes_runs, runs, tools, views
from backend.errors import Invalid
from src.plugin_api import ToolContext

from .dataset_support import ADMIN, OTHER, OWNER, make_user
from .run_support import at

CONFIG = {"family": "moss_image", "training": {"max_steps": 1800}}


@pytest.fixture
def people(trainers, monkeypatch):
    known = {user_id: make_user(user_id, admin=user_id == ADMIN) for user_id in (OWNER, OTHER, ADMIN)}
    monkeypatch.setattr(tools, "_user", known.get)
    return known


def call(tool_class, user_id, **arguments):
    return asyncio.run(tool_class().execute(ToolContext(user_id=user_id), **arguments))


def answer(tool_class, user_id, **arguments):
    result = call(tool_class, user_id, **arguments)
    assert result.success, result.error
    return json.loads(result.data)


def test_every_read_tool_is_offered_over_mcp_with_its_own_name_and_only_start_asks_approval():
    found = [tools.DatasetsTool(), tools.RunsTool(), tools.RunTool(), tools.PlanTool()]
    start = tools.StartTool()

    assert [tool.name for tool in (*found, start)] == [
        "lora_trainer_datasets", "lora_trainer_runs", "lora_trainer_run", "lora_trainer_plan", "lora_trainer_start",
    ]
    assert all(tool.read_only and tool.mcp and not tool.requires_approval and tool.description for tool in found)
    assert start.mcp and start.requires_approval and not start.read_only and start.description
    assert tools.RunTool().parameters["required"] == ["run_id"]
    assert tools.PlanTool().parameters["required"] == ["dataset_id", "models"]
    assert start.parameters["required"] == ["launch_token"]


def test_the_datasets_of_the_user_are_listed_without_those_of_others(people):
    datasets.create(people[OWNER], "Portraits", "character", "zxq", "woman")
    datasets.create(people[OTHER], "Other", "character", "qqz", "man")

    assert answer(tools.DatasetsTool, OWNER) == {
        "datasets": [{"id": datasets.list_for(people[OWNER])[0]["id"], "name": "Portraits", "recipe": "character", "trigger_word": "zxq", "class_word": "woman"}],
    }
    assert len(answer(tools.DatasetsTool, ADMIN)["datasets"]) == 2


def test_the_runs_of_the_user_come_newest_first_with_their_state_steps_and_family(people, catalogue):
    first = runs.insert(OWNER, "01M4NGDDGASNZ1SFY7236C95QW", "m", "a" * 64, CONFIG)
    second = at(runs.TRAINING)
    runs.insert(OTHER, "01M4NGDDGASNZ1SFY7236C95QW", "m", "a" * 64, CONFIG)

    listed = answer(tools.RunsTool, OWNER)["runs"]

    assert [run["id"] for run in listed] == [second["id"], first["id"]]
    assert listed[1]["state"] == runs.QUEUED and listed[1]["max_steps"] == 1800 and listed[1]["family"] == "moss_image"
    assert listed[0]["state"] == runs.TRAINING


def test_one_run_is_read_with_its_checkpoints_and_another_users_run_is_not_found(people, catalogue):
    run = runs.insert(OWNER, "01M4NGDDGASNZ1SFY7236C95QW", "m", "a" * 64, CONFIG)

    read = answer(tools.RunTool, OWNER, run_id=run["id"])
    refused = call(tools.RunTool, OTHER, run_id=run["id"])

    assert (read["id"], read["checkpoints"], read["has_result"]) == (run["id"], [], False)
    assert not refused.success and refused.error.startswith("run_not_found")
    assert call(tools.RunTool, OWNER, run_id="not an id").error.startswith("invalid_")


def test_an_unknown_user_gets_an_error_and_no_data(people):
    result = call(tools.RunsTool, "nobody")

    assert (result.success, result.data, result.error) == (False, "", tools.NO_USER)


MODELS = {"denoiser": "den", "text_encoder": "te", "vae": "vae"}
DATASET = "01M4NGDDGASNZ1SFY7236C95QW"


@pytest.fixture
def launcher(people, monkeypatch):
    seen = SimpleNamespace(checks=[], created=[], now=1000.0, can_launch=True)

    def preflight(user, app, dataset_id, request):
        seen.checks.append((user.id, app.version, dataset_id, request))
        return {"can_launch": seen.can_launch, "findings": [], "options": {"max_steps": 1800}, "estimate": {"total": 5}, "free_bytes": 9}

    def created(user, app, body):
        seen.created.append((user.id, app.version, body.dataset_id, routes_runs.plan_of(body)))
        if user.id == OTHER:
            raise Invalid("preflight_failed", "The run cannot start. See the findings.")
        return {"id": "RUN", "state": runs.QUEUED, "step": 0, views.CONFIG: {"family": "moss_image", "training": {"max_steps": 1800}}}

    monkeypatch.setattr(planning, "preflight", preflight)
    monkeypatch.setattr(routes_runs, "created", created)
    monkeypatch.setattr(tools, "_clock", lambda: seen.now)
    monkeypatch.setattr(tools, "_TOKENS", {})
    return seen


def confirm(user_id, **arguments):
    return asyncio.run(tools.StartTool().execute_confirmed(ToolContext(user_id=user_id), **arguments))


def test_the_plan_runs_the_check_on_the_running_core_and_gives_a_launch_token_only_when_the_run_can_start(launcher):
    planned = answer(tools.PlanTool, OWNER, dataset_id=DATASET, models=MODELS, options={"max_steps": 1800})

    assert launcher.checks == [(OWNER, tools.compat.running_version(), DATASET, {"models": MODELS, "options": {"max_steps": 1800}, "family": None, "start_from": None})]
    assert launcher.checks[0][1] is not None
    assert planned["can_launch"] is True and planned["launch_token"] and planned["token_expires_in_s"] == tools.TOKEN_SECONDS
    launcher.can_launch = False
    assert "launch_token" not in answer(tools.PlanTool, OWNER, dataset_id=DATASET, models=MODELS)
    assert call(tools.PlanTool, OWNER, dataset_id=DATASET, models={"vae": "vae"}).error.startswith("invalid_plan")


def test_the_start_preview_launches_nothing_and_the_confirmed_start_launches_the_planned_run_once(launcher):
    token = answer(tools.PlanTool, OWNER, dataset_id=DATASET, models=MODELS, options={"rank": 8})["launch_token"]

    preview = call(tools.StartTool, OWNER, launch_token=token)
    started = confirm(OWNER, launch_token=token)
    again = confirm(OWNER, launch_token=token)

    assert preview.success and preview.preview.action == "Start a LoRA training run" and launcher.created[1:] == []
    assert any("1800" in item for item in preview.preview.items)
    assert started.success and json.loads(started.data)["id"] == "RUN"
    assert launcher.created == [(OWNER, tools.compat.running_version(), DATASET, {"models": MODELS, "options": {"rank": 8}, "family": None, "start_from": None})]
    assert not again.success and again.error.startswith("launch_token_invalid")


def test_a_token_of_another_user_an_expired_token_or_a_refused_launch_starts_nothing(launcher):
    token = answer(tools.PlanTool, OWNER, dataset_id=DATASET, models=MODELS)["launch_token"]
    assert confirm(OTHER, launch_token=token).error.startswith("launch_token_invalid")
    assert call(tools.StartTool, OTHER, launch_token=token).error.startswith("launch_token_invalid")

    launcher.now += tools.TOKEN_SECONDS + 1
    assert confirm(OWNER, launch_token=token).error.startswith("launch_token_invalid")

    theirs = answer(tools.PlanTool, OTHER, dataset_id=DATASET, models=MODELS)["launch_token"]
    assert confirm(OTHER, launch_token=theirs).error.startswith("preflight_failed")
    assert launcher.created == [(OTHER, tools.compat.running_version(), DATASET, {"models": MODELS, "options": {}, "family": None, "start_from": None})]
