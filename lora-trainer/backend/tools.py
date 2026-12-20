import asyncio
import json

from src.plugin_api import BaseTool, ToolContext, ToolResult

from . import datasets, routes_runs, runs
from .errors import TrainerError

DATASET_FIELDS = ("id", "name", "recipe", "trigger_word", "class_word")
RUN_FIELDS = ("id", "state", "step", "queue_position", "error_code", "error_message", "created_at", "started_at", "finished_at")
CHECKPOINT_FIELDS = ("id", "step", "identity_score")
RUN_ID = "run_id"
NO_USER = "user_not_found: the signed-in user could not be found"


def _user(user_id):
    from src.plugin_api.identity import get_user

    return get_user(user_id)


def _run_brief(run):
    config = run.get(routes_runs.CONFIG) or {}
    total = config.get("training", {}).get("max_steps")
    return {**{name: run.get(name) for name in RUN_FIELDS}, "max_steps": total, "family": config.get("family")}


def list_datasets(user):
    return {"datasets": [{name: dataset[name] for name in DATASET_FIELDS} for dataset in datasets.list_for(user)]}


def list_runs(user):
    return {
        "runs": [
            {**_run_brief(run), "dataset": run["dataset"] and {name: run["dataset"][name] for name in DATASET_FIELDS}}
            for run in routes_runs.listed(user)
        ]
    }


def read_run(user, run_id):
    run = routes_runs.detailed(user, run_id)
    checkpoints = [{name: row[name] for name in CHECKPOINT_FIELDS} for row in run["checkpoints"]]
    return {**_run_brief(run), "checkpoints": checkpoints, "has_result": run["state"] in (runs.SELECTING, runs.EXPORTING, runs.DONE)}


class LoraTrainerTool(BaseTool):
    group = "LoRA Trainer"
    context_group = "lora_trainer"
    read_only = True
    mcp = True

    def work(self, user, arguments):
        raise NotImplementedError

    async def execute(self, context: ToolContext, **kwargs) -> ToolResult:
        user = await asyncio.to_thread(_user, context.user_id)
        if user is None:
            return ToolResult(success=False, data="", error=NO_USER)
        try:
            found = await asyncio.to_thread(self.work, user, kwargs)
        except TrainerError as error:
            return ToolResult(success=False, data="", error=f"{error.code}: {error.message}")
        return ToolResult(success=True, data=json.dumps(found, ensure_ascii=False))


class DatasetsTool(LoraTrainerTool):
    name = "lora_trainer_datasets"
    user_description = "Lists your LoRA Trainer datasets."

    @property
    def description(self) -> str:
        return (
            "List the user's LoRA Trainer datasets: the image sets a LoRA of a person is trained on. "
            "Returns id, name, recipe, trigger word and class word of each."
        )

    @property
    def parameters(self):
        return {"type": "object", "properties": {}}

    def work(self, user, arguments):
        return list_datasets(user)


class RunsTool(LoraTrainerTool):
    name = "lora_trainer_runs"
    user_description = "Lists your LoRA training runs and their state."

    @property
    def description(self) -> str:
        return (
            "List the user's LoRA Trainer runs, newest first: state (queued, running, paused, selecting, done, failed...), "
            "step reached out of max_steps, place in the queue, model family and dataset."
        )

    @property
    def parameters(self):
        return {"type": "object", "properties": {}}

    def work(self, user, arguments):
        return list_runs(user)


class RunTool(LoraTrainerTool):
    name = "lora_trainer_run"
    user_description = "Reads one LoRA training run, with its checkpoints and their identity scores."

    @property
    def description(self) -> str:
        return (
            "Read one LoRA Trainer run by id: state, step, error if any, and its checkpoints with the identity score "
            "of each (higher means the samples look more like the dataset person; null until scored)."
        )

    @property
    def parameters(self):
        return {
            "type": "object",
            "properties": {RUN_ID: {"type": "string", "description": "Id of the run, from lora_trainer_runs"}},
            "required": [RUN_ID],
        }

    def work(self, user, arguments):
        return read_run(user, arguments.get(RUN_ID))
