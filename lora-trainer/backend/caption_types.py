import json

from . import database
from .engine_modules import config

COLUMN = "captioned_for"
ITEMS_TABLE = "lora_trainer_dataset_items"
STYLED = "styled_captions"
PROSE = config.CAPTION_STYLES[0]


def read(item):
    return json.loads(item[COLUMN]) if item.get(COLUMN) else {}


def _stored(marks):
    return json.dumps(marks, sort_keys=True) if marks else None


def without(item, style):
    return _stored({name: recipe for name, recipe in read(item).items() if name != style})


def _captioned(item):
    styled = json.loads(item[STYLED]) if item[STYLED] else {}
    return [style for style, text in {PROSE: item["caption"], **styled}.items() if text]


def follow(cursor, dataset_id, before, after):
    if before == after:
        return
    cursor.execute(f"SELECT * FROM {ITEMS_TABLE} WHERE dataset_id = ?", (dataset_id,))
    for item in [dict(row) for row in cursor.fetchall()]:
        written_for = {style: read(item).get(style, before) for style in _captioned(item)}
        marks = {style: recipe for style, recipe in written_for.items() if recipe != after}
        database.update(cursor, ITEMS_TABLE, item["id"], {COLUMN: _stored(marks)})


def keep(dataset_id):
    with database.cursor() as cursor:
        cursor.execute(f"UPDATE {ITEMS_TABLE} SET {COLUMN} = NULL WHERE dataset_id = ?", (dataset_id,))
