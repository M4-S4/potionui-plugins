import json
import re
import shutil

from src.plugin_api import generate_ulid

from . import access, paths
from .recipes import RECIPES
from .errors import Conflict, Forbidden, Invalid, NotFound

NAME_MAX = 80
CLASS_WORD_MAX = 40
TABLE = "lora_trainer_datasets"
ITEMS_TABLE = "lora_trainer_dataset_items"
ACTIVE_ITEM = "active"
VERSIONS_TABLE = "lora_trainer_dataset_versions"
RUNS_TABLE = "lora_trainer_runs"
CHECKPOINTS_TABLE = "lora_trainer_checkpoints"
TRIGGER_WORD_RE = re.compile(r"[A-Za-z0-9_-]{2,32}")
TRAINING_NOT_ALLOWED = ("training_not_allowed", "You are not allowed to train")


def check_id(value, kind):
    try:
        return paths.check_ulid(value, kind)
    except ValueError as error:
        raise Invalid("invalid_id", str(error)) from None


def _name(value):
    text = value.strip() if isinstance(value, str) else ""
    if not 1 <= len(text) <= NAME_MAX:
        raise Invalid("invalid_name", f"The name must have 1 to {NAME_MAX} characters")
    return text


def _recipe(value):
    if value not in RECIPES:
        raise Invalid("invalid_recipe", f"The recipe must be one of {', '.join(RECIPES)}")
    return value


def _trigger_word(value):
    if not isinstance(value, str) or not TRIGGER_WORD_RE.fullmatch(value):
        raise Invalid("invalid_trigger_word", "The trigger word has 2 to 32 letters, digits, underscores or hyphens")
    return value


def _class_word(value):
    text = value.strip() if isinstance(value, str) else ""
    if not 1 <= len(text) <= CLASS_WORD_MAX or len(text.splitlines()) != 1:
        raise Invalid("invalid_class_word", f"The class word is a single line of 1 to {CLASS_WORD_MAX} characters")
    return text


def _check_name_free(cursor, owner_id, name, dataset_id=None):
    cursor.execute(f"SELECT id, name FROM {TABLE} WHERE owner_user_id = ?", (owner_id,))
    if any(row["name"].casefold() == name.casefold() and row["id"] != dataset_id for row in cursor.fetchall()):
        raise Conflict("name_taken", "You already have a dataset with this name")


def fetch(cursor, table, row_id):
    cursor.execute(f"SELECT * FROM {table} WHERE id = ?", (row_id,))
    row = cursor.fetchone()
    return None if row is None else dict(row)


def _row(cursor, dataset_id):
    return fetch(cursor, TABLE, dataset_id)


def create(user, name, recipe, trigger_word, class_word):
    from src.plugin_api import db

    if not access.can_train(user):
        raise Forbidden(*TRAINING_NOT_ALLOWED)
    values = (_name(name), _recipe(recipe), _trigger_word(trigger_word), _class_word(class_word))
    dataset_id = generate_ulid()
    with db.get_cursor() as cursor:
        _check_name_free(cursor, user.id, values[0])
        cursor.execute(
            f"INSERT INTO {TABLE} (id, owner_user_id, name, recipe, trigger_word, class_word) VALUES (?, ?, ?, ?, ?, ?)",
            (dataset_id, user.id, *values),
        )
        return _row(cursor, dataset_id)


def ids_of(owner_id):
    from src.plugin_api import db

    with db.get_cursor() as cursor:
        cursor.execute(f"SELECT id FROM {TABLE} WHERE owner_user_id = ? ORDER BY id", (owner_id,))
        return [row["id"] for row in cursor.fetchall()]


def list_for(user):
    from src.plugin_api import db

    active = f"FROM {ITEMS_TABLE} WHERE dataset_id = {TABLE}.id AND state = '{ACTIVE_ITEM}'"
    summary = f"(SELECT media_ref {active} ORDER BY id LIMIT 1) AS cover, (SELECT COUNT(*) {active}) AS images"
    with db.get_cursor() as cursor:
        if access.is_admin(user):
            cursor.execute(f"SELECT *, {summary} FROM {TABLE} ORDER BY id")
        else:
            cursor.execute(f"SELECT *, {summary} FROM {TABLE} WHERE owner_user_id = ? ORDER BY id", (user.id,))
        return [{**row, "cover": row["cover"] and json.loads(row["cover"])} for row in map(dict, cursor.fetchall())]


def get(user, dataset_id):
    from src.plugin_api import db

    check_id(dataset_id, "dataset")
    with db.get_cursor() as cursor:
        row = _row(cursor, dataset_id)
    if row is None or not access.can_see(user, row["owner_user_id"]):
        raise NotFound("dataset_not_found", "This dataset does not exist")
    return row


def own(user, dataset_id):
    dataset = get(user, dataset_id)
    if dataset["owner_user_id"] != user.id:
        raise Forbidden("not_the_owner", "Only the owner of a dataset can change it")
    return dataset


def child(user, table, row_id, kind):
    from src.plugin_api import db

    check_id(row_id, kind)
    with db.get_cursor() as cursor:
        row = fetch(cursor, table, row_id)
    if row is not None:
        try:
            get(user, row["dataset_id"])
            return row
        except NotFound:
            pass
    raise NotFound(f"{kind}_not_found", f"This {kind} does not exist")


def update(user, dataset_id, *, name=None, trigger_word=None, class_word=None):
    from src.plugin_api import db

    dataset = own(user, dataset_id)
    changes = {}
    if name is not None:
        changes["name"] = _name(name)
    if trigger_word is not None:
        changes["trigger_word"] = _trigger_word(trigger_word)
    if class_word is not None:
        changes["class_word"] = _class_word(class_word)
    with db.get_cursor() as cursor:
        if "name" in changes:
            _check_name_free(cursor, dataset["owner_user_id"], changes["name"], dataset_id)
        if changes:
            assignments = ", ".join(f"{column} = ?" for column in changes)
            cursor.execute(
                f"UPDATE {TABLE} SET {assignments}, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (*changes.values(), dataset_id),
            )
        return _row(cursor, dataset_id)


def delete(user, dataset_id):
    from src.plugin_api import db

    get(user, dataset_id)
    with db.get_cursor() as cursor:
        cursor.execute(
            f"SELECT 1 FROM {RUNS_TABLE} WHERE dataset_version_id IN (SELECT id FROM {VERSIONS_TABLE} WHERE dataset_id = ?) LIMIT 1",
            (dataset_id,),
        )
        if cursor.fetchone() is not None:
            raise Conflict("dataset_in_use", "A run uses a version of this dataset")
        for table in (ITEMS_TABLE, VERSIONS_TABLE):
            cursor.execute(f"DELETE FROM {table} WHERE dataset_id = ?", (dataset_id,))
        cursor.execute(f"DELETE FROM {TABLE} WHERE id = ?", (dataset_id,))
    folder = paths.dataset_dir(paths.roots(), dataset_id)
    if folder.exists():
        shutil.rmtree(folder)
