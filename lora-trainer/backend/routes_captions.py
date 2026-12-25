from fastapi import APIRouter, Depends
from src.plugin_api import User, get_current_active_user

from . import base_models, captions, dataset_items, datasets
from .errors import Conflict, TrainerError
from .routes_common import answer, refusal, refused, wrap

router = APIRouter()


def job_view(user, dataset_id):
    template = captions.template(datasets.get(user, dataset_id))
    return {**captions.state(user, dataset_id), "template": template, "styles": base_models.caption_styles()}


async def suggestion(user, item_id, style):
    from src.plugin_api.prompts import PromptWriteRefused

    dataset_items.check_style(style, tuple(captions.INSTRUCTIONS))
    item = dataset_items.owned(user, item_id)
    dataset = datasets.get(user, item["dataset_id"])
    try:
        text, *variants = await captions.caption_item(user, dataset, item, style)
    except PromptWriteRefused as error:
        raise refusal(Conflict.status, error.code, str(error)) from None
    return {"text": text, "full": captions.full_caption(dataset, text), "variants": variants}


@router.get("/captions/writer")
def read_writer(user: User = Depends(get_current_active_user)):
    return answer(lambda: captions.writer_state(user))


@router.get("/datasets/{dataset_id}/captions")
def read_job(dataset_id: str, user: User = Depends(get_current_active_user)):
    return answer(lambda: job_view(user, dataset_id))


@router.post("/datasets/{dataset_id}/captions")
async def start_job(
    dataset_id: str, style: str = dataset_items.PROSE, rewrite: bool = False, user: User = Depends(get_current_active_user),
):
    try:
        return wrap(await captions.start(user, dataset_id, style, rewrite))
    except TrainerError as error:
        raise refused(error) from None


@router.delete("/datasets/{dataset_id}/captions")
def cancel_job(dataset_id: str, user: User = Depends(get_current_active_user)):
    return answer(lambda: captions.cancel(user, dataset_id))


@router.post("/datasets/{dataset_id}/captions/keep")
def keep_captions(dataset_id: str, user: User = Depends(get_current_active_user)):
    return answer(lambda: captions.keep(user, dataset_id))


@router.post("/items/{item_id}/caption")
async def suggest_caption(item_id: str, style: str = dataset_items.PROSE, user: User = Depends(get_current_active_user)):
    try:
        return wrap(await suggestion(user, item_id, style))
    except TrainerError as error:
        raise refused(error) from None
