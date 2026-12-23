import json

from src.plugin_api import generate_ulid

from . import datasets
from .errors import Invalid

if __name__.count(".") >= 2:
    from ..engine import captions as caption_text
    from ..engine.config import CAPTION_STYLES
else:
    from engine import captions as caption_text
    from engine.config import CAPTION_STYLES

MAX_ITEMS = 200
MAX_CAPTION = 2000
MAX_JSON_CAPTION = 10_000
MAX_VARIANTS = 3
ACTIVE = datasets.ACTIVE_ITEM
STATES = (ACTIVE, "excluded")
IMAGE = "image"
TABLE = datasets.ITEMS_TABLE
PROSE, TAGS, JSON = CAPTION_STYLES
STYLED = "styled_captions"


def canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _check_images(user, refs):
    from src.plugin_api import media

    for ref in refs:
        try:
            resolved = media.resolve_media_ref(user, ref)
        except media.MediaRefError as error:
            raise Invalid(error.code, str(error)) from None
        if str(resolved["media_type"]).lower() != IMAGE:
            raise Invalid("not_an_image", "Only images can be added to a dataset")


def _row(cursor, item_id):
    return datasets.fetch(cursor, TABLE, item_id)


def add(user, dataset_id, refs):
    from src.plugin_api import db

    datasets.own(user, dataset_id)
    _check_images(user, refs)
    with db.get_cursor() as cursor:
        cursor.execute(f"SELECT media_ref FROM {TABLE} WHERE dataset_id = ?", (dataset_id,))
        present = {row["media_ref"] for row in cursor.fetchall()}
        count = len(present)
        fresh, skipped = [], []
        for ref in refs:
            text = canonical_json(ref)
            if text in present:
                skipped.append(ref)
            else:
                present.add(text)
                fresh.append(text)
        if count + len(fresh) > MAX_ITEMS:
            raise Invalid("too_many_items", f"A dataset holds at most {MAX_ITEMS} items")
        added = []
        for text in fresh:
            item_id = generate_ulid()
            cursor.execute(
                f"INSERT INTO {TABLE} (id, dataset_id, media_ref, caption, state) VALUES (?, ?, ?, '', ?)",
                (item_id, dataset_id, text, ACTIVE),
            )
            added.append(_row(cursor, item_id))
    return {"added": added, "skipped": skipped}


def list_for(user, dataset_id):
    from src.plugin_api import db

    datasets.get(user, dataset_id)
    with db.get_cursor() as cursor:
        cursor.execute(f"SELECT * FROM {TABLE} WHERE dataset_id = ? ORDER BY id", (dataset_id,))
        return [dict(row) for row in cursor.fetchall()]


def owned(user, item_id):
    item = datasets.child(user, TABLE, item_id, "item")
    datasets.own(user, item["dataset_id"])
    return item


def _set(user, item_id, column, value):
    from src.plugin_api import db

    owned(user, item_id)
    with db.get_cursor() as cursor:
        cursor.execute(f"UPDATE {TABLE} SET {column} = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (value, item_id))
        return _row(cursor, item_id)


def styled_of(item):
    return json.loads(item[STYLED]) if item.get(STYLED) else {}


def caption_for(item, style):
    return item["caption"] if style == PROSE else styled_of(item).get(style, "")


def check_style(style, known=CAPTION_STYLES):
    if style not in known:
        raise Invalid("invalid_caption_style", f"The caption style must be one of {', '.join(known)}")


def _one_json_line(text):
    caption = caption_text.structured(text)
    if caption is None:
        raise Invalid(
            "invalid_json_caption",
            f"A JSON caption is one JSON object with a text under {caption_text.HEADLINE} and an object under {caption_text.COMPOSITION}",
        )
    return caption_text.one_line(caption)


def set_caption(user, item_id, caption, style=PROSE):
    check_style(style)
    text = caption.strip() if isinstance(caption, str) else None
    limit = MAX_JSON_CAPTION if style == JSON else MAX_CAPTION
    if text is None or len(text) > limit:
        raise Invalid("invalid_caption", f"A caption is a text of at most {limit} characters")
    if style == JSON and text:
        text = _one_json_line(text)
    if style == PROSE:
        return _set(user, item_id, "caption", text)
    return _set(user, item_id, STYLED, canonical_json({**styled_of(owned(user, item_id)), style: text}))


def variants_of(item):
    return json.loads(item["variants"]) if item.get("variants") else []


def variants_for(item, style):
    return variants_of(item) if style == PROSE else []


def set_variants(user, item_id, variants):
    valid = isinstance(variants, list) and all(isinstance(text, str) for text in variants)
    texts = list(dict.fromkeys(text.strip() for text in variants if text.strip())) if valid else []
    if not valid or len(texts) > MAX_VARIANTS or any(len(text) > MAX_CAPTION for text in texts):
        raise Invalid(
            "invalid_variants",
            f"Variants are a list of at most {MAX_VARIANTS} texts of at most {MAX_CAPTION} characters each",
        )
    return _set(user, item_id, "variants", json.dumps(texts))


def set_state(user, item_id, state):
    if state not in STATES:
        raise Invalid("invalid_state", f"The state must be one of {', '.join(STATES)}")
    return _set(user, item_id, "state", state)


def remove(user, item_id):
    from src.plugin_api import db

    owned(user, item_id)
    with db.get_cursor() as cursor:
        cursor.execute(f"DELETE FROM {TABLE} WHERE id = ?", (item_id,))
