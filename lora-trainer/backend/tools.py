import asyncio
import json
import secrets
import threading
import time
from types import SimpleNamespace

from pydantic import ValidationError
from src.plugin_api import BaseTool, ToolContext, ToolResult
from src.plugin_api.chat import ToolApprovalPreview

from . import compat, datasets, planning, routes_runs, runs
from .errors import Invalid, TrainerError

DATASET_FIELDS = ("id", "name", "recipe", "trigger_word", "class_word")
RUN_FIELDS = ("id", "state", "step", "queue_position", "error_code", "error_message", "created_at", "started_at", "finished_at")
CHECKPOINT_FIELDS = ("id", "step", "identity_score")
RUN_ID = "run_id"
DATASET_ID = "dataset_id"
MODELS = "models"
OPTIONS = "options"
FAMILY = "family"
LAUNCH_TOKEN = "launch_token"
TOKEN_SECONDS = 600
TOKEN_BYTES = 24
BAD_TOKEN = ("launch_token_invalid", "This launch token is unknown, used or expired. Call lora_trainer_plan again.")
_TOKENS = {}
_TOKENS_LOCK = threading.Lock()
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


def _clock():
    return time.monotonic()


def _app():
    return SimpleNamespace(version=compat.running_version())


def _parsed(model, fields):
    try:
        return model(**fields)
    except ValidationError as error:
        raise Invalid("invalid_plan", f"The plan is not valid: {error.errors()[0]['msg']}") from None


def plan_run(user, arguments):
    body = _parsed(routes_runs.NewRun, {
        DATASET_ID: arguments.get(DATASET_ID), MODELS: arguments.get(MODELS),
        OPTIONS: arguments.get(OPTIONS) or {}, FAMILY: arguments.get(FAMILY),
    })
    result = planning.preflight(user, _app(), body.dataset_id, routes_runs.plan_of(body))
    if not result["can_launch"]:
        return result
    token = secrets.token_urlsafe(TOKEN_BYTES)
    now = _clock()
    with _TOKENS_LOCK:
        for known in [known for known, entry in _TOKENS.items() if entry[0] <= now]:
            del _TOKENS[known]
        _TOKENS[token] = (now + TOKEN_SECONDS, user.id, body, result)
    return {**result, LAUNCH_TOKEN: token, "token_expires_in_s": TOKEN_SECONDS}


def _planned(user, token, take):
    with _TOKENS_LOCK:
        entry = _TOKENS.get(token) if isinstance(token, str) else None
        if entry is None or entry[1] != user.id or entry[0] <= _clock():
            raise Invalid(*BAD_TOKEN)
        if take:
            del _TOKENS[token]
    return entry[2], entry[3]


def _preview(body, result):
    options = result.get(OPTIONS) or {}
    items = [f"Dataset {body.dataset_id}", f"Base model {body.models.denoiser}"]
    items += [f"{name}: {value}" for name, value in sorted(options.items()) if name in ("max_steps", "rank", "resolution")]
    return ToolApprovalPreview(action="Start a LoRA training run", target="on this server's graphics card", items=items)


def preview_start(user, arguments):
    body, result = _planned(user, arguments.get(LAUNCH_TOKEN), take=False)
    return {"will_start": {DATASET_ID: body.dataset_id, MODELS: body.models.model_dump(), OPTIONS: result.get(OPTIONS)}}, _preview(body, result)


def start_run(user, arguments):
    body, _result = _planned(user, arguments.get(LAUNCH_TOKEN), take=True)
    return _run_brief(routes_runs.created(user, _app(), body))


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

    async def _answer(self, context, work, arguments) -> ToolResult:
        user = await asyncio.to_thread(_user, context.user_id)
        if user is None:
            return ToolResult(success=False, data="", error=NO_USER)
        try:
            found = await asyncio.to_thread(work, user, arguments)
        except TrainerError as error:
            return ToolResult(success=False, data="", error=f"{error.code}: {error.message}")
        found, preview = found if isinstance(found, tuple) else (found, None)
        return ToolResult(success=True, data=json.dumps(found, ensure_ascii=False), preview=preview)

    async def execute(self, context: ToolContext, **kwargs) -> ToolResult:
        return await self._answer(context, self.work, kwargs)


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


class PlanTool(LoraTrainerTool):
    name = "lora_trainer_plan"
    user_description = "Checks a LoRA training run before it starts and gives a short-lived launch token."

    @property
    def description(self) -> str:
        return (
            "Run the Check of a new LoRA Trainer run without starting it: dataset images, base model, graphics card, disk "
            "and plan limits. Returns can_launch, the findings (blocking ones explain what to fix), the settled options and "
            "the disk estimate. When can_launch is true it also returns launch_token, valid 10 minutes and once, for "
            "lora_trainer_start. Model ids come from list_models: a diffusion model the trainer reads, its text encoder and "
            "VAE, or a checkpoint that holds all three, given alone as the denoiser."
        )

    @property
    def parameters(self):
        model = {"type": "string"}
        return {
            "type": "object",
            "properties": {
                DATASET_ID: {"type": "string", "description": "Id of the dataset, from lora_trainer_datasets"},
                MODELS: {
                    "type": "object",
                    "properties": {"denoiser": model, "text_encoder": model, "vae": model},
                    "required": ["denoiser"],
                    "description": "Model ids of the base model files",
                },
                OPTIONS: {"type": "object", "description": "Run options to change, such as max_steps or rank; omit for the recipe defaults"},
                FAMILY: {"type": "string", "description": "Model family; omit to take the one of the base model"},
            },
            "required": [DATASET_ID, MODELS],
        }

    def work(self, user, arguments):
        return plan_run(user, arguments)


class StartTool(LoraTrainerTool):
    name = "lora_trainer_start"
    user_description = "Starts a LoRA training run that lora_trainer_plan checked."
    read_only = False
    requires_approval = True

    @property
    def description(self) -> str:
        return (
            "Start the LoRA Trainer run that lora_trainer_plan checked, with its launch_token. The Check runs again first; "
            "the run joins the queue and takes the graphics card for hours, pausing when a generation starts. "
            "A token works once, for the user who planned it."
        )

    @property
    def parameters(self):
        return {
            "type": "object",
            "properties": {LAUNCH_TOKEN: {"type": "string", "description": "launch_token from lora_trainer_plan"}},
            "required": [LAUNCH_TOKEN],
        }

    def work(self, user, arguments):
        return preview_start(user, arguments)

    async def execute_confirmed(self, context: ToolContext, **kwargs) -> ToolResult:
        return await self._answer(context, start_run, kwargs)
