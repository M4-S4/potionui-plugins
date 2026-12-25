import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from src.plugin_api import User, get_current_active_user

from . import caption_types, dataset_items, datasets
from .errors import Invalid
from .routes_common import answer

router = APIRouter()


class DatasetFields(BaseModel):
    name: str
    recipe: str
    trigger_word: str
    class_word: str


class DatasetChanges(BaseModel):
    name: Optional[str] = None
    recipe: Optional[str] = None
    trigger_word: Optional[str] = None
    class_word: Optional[str] = None


class NewItems(BaseModel):
    refs: List[Dict[str, Any]]


class ItemChanges(BaseModel):
    caption: Optional[str] = None
    style: str = dataset_items.PROSE
    variants: Optional[List[Any]] = None
    state: Optional[str] = None


def item_view(item):
    return {
        **item, "media_ref": json.loads(item["media_ref"]), "preflight": json.loads(item["preflight"]) if item["preflight"] else None,
        "variants": dataset_items.variants_of(item), dataset_items.STYLED: dataset_items.styled_of(item),
        caption_types.COLUMN: caption_types.read(item),
    }


def change_item(user, item_id, changes):
    if changes.caption is None and changes.variants is None and changes.state is None:
        raise Invalid("nothing_to_change", "Give a caption, variants or a state")
    item = None
    if changes.caption is not None:
        item = dataset_items.set_caption(user, item_id, changes.caption, changes.style)
    if changes.variants is not None:
        item = dataset_items.set_variants(user, item_id, changes.variants)
    if changes.state is not None:
        item = dataset_items.set_state(user, item_id, changes.state)
    return item_view(item)


def add_items(user, dataset_id, refs):
    result = dataset_items.add(user, dataset_id, refs)
    return {"added": [item_view(item) for item in result["added"]], "skipped": result["skipped"]}


@router.get("/datasets")
def list_datasets(user: User = Depends(get_current_active_user)):
    return answer(lambda: datasets.list_for(user))


@router.post("/datasets")
def create_dataset(fields: DatasetFields, user: User = Depends(get_current_active_user)):
    return answer(lambda: datasets.create(user, fields.name, fields.recipe, fields.trigger_word, fields.class_word))


@router.get("/datasets/{dataset_id}")
def read_dataset(dataset_id: str, user: User = Depends(get_current_active_user)):
    return answer(lambda: datasets.get(user, dataset_id))


@router.patch("/datasets/{dataset_id}")
def update_dataset(dataset_id: str, changes: DatasetChanges, user: User = Depends(get_current_active_user)):
    return answer(lambda: datasets.update(user, dataset_id, **changes.model_dump()))


@router.delete("/datasets/{dataset_id}")
def delete_dataset(dataset_id: str, user: User = Depends(get_current_active_user)):
    return answer(lambda: datasets.delete(user, dataset_id))


@router.get("/datasets/{dataset_id}/items")
def list_items(dataset_id: str, user: User = Depends(get_current_active_user)):
    return answer(lambda: [item_view(item) for item in dataset_items.list_for(user, dataset_id)])


@router.post("/datasets/{dataset_id}/items")
def create_items(dataset_id: str, items: NewItems, user: User = Depends(get_current_active_user)):
    return answer(lambda: add_items(user, dataset_id, items.refs))


@router.patch("/items/{item_id}")
def update_item(item_id: str, changes: ItemChanges, user: User = Depends(get_current_active_user)):
    return answer(lambda: change_item(user, item_id, changes))


@router.delete("/items/{item_id}")
def delete_item(item_id: str, user: User = Depends(get_current_active_user)):
    return answer(lambda: dataset_items.remove(user, item_id))
