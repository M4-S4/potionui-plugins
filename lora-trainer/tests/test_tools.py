import asyncio
import json

import pytest
from backend import datasets, runs, tools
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


def test_every_tool_is_a_read_only_tool_offered_over_mcp_with_its_own_name():
    found = [tools.DatasetsTool(), tools.RunsTool(), tools.RunTool()]

    assert [tool.name for tool in found] == ["lora_trainer_datasets", "lora_trainer_runs", "lora_trainer_run"]
    assert all(tool.read_only and tool.mcp and not tool.requires_approval and tool.description for tool in found)
    assert tools.RunTool().parameters["required"] == ["run_id"]


def test_the_datasets_of_the_user_are_listed_without_those_of_others(people):
    datasets.create(people[OWNER], "Portraits", "character", "zxq", "woman")
    datasets.create(people[OTHER], "Other", "character", "qqz", "man")

    assert answer(tools.DatasetsTool, OWNER) == {
        "datasets": [{"id": datasets.list_for(people[OWNER])[0]["id"], "name": "Portraits", "recipe": "character", "trigger_word": "zxq", "class_word": "woman"}],
    }
    assert len(answer(tools.DatasetsTool, ADMIN)["datasets"]) == 2


def test_the_runs_of_the_user_come_newest_first_with_their_state_steps_and_family(people):
    first = runs.insert(OWNER, "01M4NGDDGASNZ1SFY7236C95QW", "m", "a" * 64, CONFIG)
    second = at(runs.TRAINING)
    runs.insert(OTHER, "01M4NGDDGASNZ1SFY7236C95QW", "m", "a" * 64, CONFIG)

    listed = answer(tools.RunsTool, OWNER)["runs"]

    assert [run["id"] for run in listed] == [second["id"], first["id"]]
    assert listed[1]["state"] == runs.QUEUED and listed[1]["max_steps"] == 1800 and listed[1]["family"] == "moss_image"
    assert listed[0]["state"] == runs.TRAINING


def test_one_run_is_read_with_its_checkpoints_and_another_users_run_is_not_found(people):
    run = runs.insert(OWNER, "01M4NGDDGASNZ1SFY7236C95QW", "m", "a" * 64, CONFIG)

    read = answer(tools.RunTool, OWNER, run_id=run["id"])
    refused = call(tools.RunTool, OTHER, run_id=run["id"])

    assert (read["id"], read["checkpoints"], read["has_result"]) == (run["id"], [], False)
    assert not refused.success and refused.error.startswith("run_not_found")
    assert call(tools.RunTool, OWNER, run_id="not an id").error.startswith("invalid_")


def test_an_unknown_user_gets_an_error_and_no_data(people):
    result = call(tools.RunsTool, "nobody")

    assert (result.success, result.data, result.error) == (False, "", tools.NO_USER)
