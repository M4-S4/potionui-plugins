import pytest
from backend import datasets, paths
from backend.errors import Conflict, Forbidden, Invalid, NotFound

from .conftest import ULID
from .dataset_support import ADMIN, OTHER, OUTSIDER, OWNER, make_user

FIELDS = {"name": "Portraits", "recipe": "character", "trigger_word": "zxq_1", "class_word": "woman"}


def create(user_id=OWNER, **changes):
    return datasets.create(make_user(user_id, admin=user_id == ADMIN), **{**FIELDS, **changes})


def stored_ids(db, table):
    with db.get_cursor() as cursor:
        cursor.execute(f"SELECT id FROM {table} ORDER BY id")
        return [row["id"] for row in cursor.fetchall()]


def test_a_trainer_creates_a_dataset_they_own(trainers):
    dataset = create(name="  Portraits  ", class_word=" woman ")

    assert paths.check_ulid(dataset["id"], "dataset") == dataset["id"]
    assert {key: dataset[key] for key in ("owner_user_id", *FIELDS)} == {"owner_user_id": OWNER, **FIELDS}
    assert datasets.get(make_user(OWNER), dataset["id"]) == dataset


def test_an_admin_creates_a_dataset(trainers):
    assert create(ADMIN)["owner_user_id"] == ADMIN


def test_a_user_who_may_not_train_cannot_create_a_dataset(trainers):
    with pytest.raises(Forbidden) as refused:
        create(OUTSIDER)

    assert refused.value.code == "training_not_allowed"
    assert stored_ids(trainers, "lora_trainer_datasets") == []


@pytest.mark.parametrize(
    "changes, code",
    [
        ({"name": ""}, "invalid_name"),
        ({"name": "   "}, "invalid_name"),
        ({"name": "x" * 81}, "invalid_name"),
        ({"name": None}, "invalid_name"),
        ({"recipe": "landscape"}, "invalid_recipe"),
        ({"trigger_word": "z"}, "invalid_trigger_word"),
        ({"trigger_word": "z" * 33}, "invalid_trigger_word"),
        ({"trigger_word": "two words"}, "invalid_trigger_word"),
        ({"trigger_word": "zéq"}, "invalid_trigger_word"),
        ({"trigger_word": " zxq"}, "invalid_trigger_word"),
        ({"trigger_word": "zxq\n"}, "invalid_trigger_word"),
        ({"class_word": ""}, "invalid_class_word"),
        ({"class_word": "  "}, "invalid_class_word"),
        ({"class_word": "x" * 41}, "invalid_class_word"),
        ({"class_word": "young\nwoman"}, "invalid_class_word"),
        ({"class_word": 3}, "invalid_class_word"),
    ],
)
def test_invalid_fields_are_refused_and_nothing_is_stored(trainers, changes, code):
    with pytest.raises(Invalid) as refused:
        create(**changes)

    assert refused.value.code == code
    assert stored_ids(trainers, "lora_trainer_datasets") == []


def test_the_longest_accepted_fields(trainers):
    dataset = create(name="n" * 80, trigger_word="t" * 32, class_word="c" * 40)

    assert (len(dataset["name"]), len(dataset["trigger_word"]), len(dataset["class_word"])) == (80, 32, 40)


def test_a_name_is_unique_per_owner_without_regard_to_case(trainers):
    create()

    with pytest.raises(Conflict) as refused:
        create(name="  PORTRAITS ")

    assert refused.value.code == "name_taken"
    assert create(OTHER)["name"] == FIELDS["name"]


def test_a_user_lists_their_own_datasets_and_an_admin_lists_every_dataset(trainers):
    first = create(name="First")
    second = create(name="Second")
    others = create(OTHER)

    assert [dataset["id"] for dataset in datasets.list_for(make_user(OWNER))] == [first["id"], second["id"]]
    assert [dataset["id"] for dataset in datasets.list_for(make_user(OTHER))] == [others["id"]]
    assert [dataset["id"] for dataset in datasets.list_for(make_user(ADMIN, admin=True))] == [first["id"], second["id"], others["id"]]


def test_a_user_does_not_see_another_users_dataset(trainers):
    dataset = create()

    with pytest.raises(NotFound) as refused:
        datasets.get(make_user(OTHER), dataset["id"])

    assert refused.value.code == "dataset_not_found"
    assert datasets.get(make_user(ADMIN, admin=True), dataset["id"])["id"] == dataset["id"]


def test_an_unknown_dataset_is_not_found_and_a_malformed_id_is_invalid(trainers):
    with pytest.raises(NotFound) as unknown:
        datasets.get(make_user(OWNER), ULID)
    with pytest.raises(Invalid) as malformed:
        datasets.get(make_user(OWNER), "../escape")

    assert (unknown.value.code, malformed.value.code) == ("dataset_not_found", "invalid_id")


def test_an_update_changes_only_the_given_fields(trainers):
    dataset = create()

    updated = datasets.update(make_user(OWNER), dataset["id"], name=" Faces ", class_word="man")

    assert {key: updated[key] for key in FIELDS} == {**FIELDS, "name": "Faces", "class_word": "man"}
    assert datasets.update(make_user(OWNER), dataset["id"], trigger_word="abc")["trigger_word"] == "abc"
    assert datasets.get(make_user(OWNER), dataset["id"])["name"] == "Faces"


def test_the_recipe_of_a_dataset_can_be_changed(trainers):
    dataset = create()

    assert datasets.update(make_user(OWNER), dataset["id"], recipe="style")["recipe"] == "style"
    assert {key: datasets.get(make_user(OWNER), dataset["id"])[key] for key in FIELDS} == {**FIELDS, "recipe": "style"}


def test_an_update_validates_like_a_creation(trainers):
    dataset = create()
    create(name="Taken")

    for changes, error, code in [
        ({"name": ""}, Invalid, "invalid_name"),
        ({"trigger_word": "a b"}, Invalid, "invalid_trigger_word"),
        ({"class_word": "a\rb"}, Invalid, "invalid_class_word"),
        ({"recipe": "landscape"}, Invalid, "invalid_recipe"),
        ({"name": "taken"}, Conflict, "name_taken"),
    ]:
        with pytest.raises(error) as refused:
            datasets.update(make_user(OWNER), dataset["id"], **changes)
        assert refused.value.code == code
    assert datasets.get(make_user(OWNER), dataset["id"]) == dataset


def test_a_dataset_keeps_its_own_name_under_another_case(trainers):
    dataset = create()

    assert datasets.update(make_user(OWNER), dataset["id"], name="PORTRAITS")["name"] == "PORTRAITS"


def test_another_user_can_neither_update_nor_delete_a_dataset(trainers):
    dataset = create()

    for action in (lambda: datasets.update(make_user(OTHER), dataset["id"], name="Mine"), lambda: datasets.delete(make_user(OTHER), dataset["id"])):
        with pytest.raises(NotFound):
            action()
    assert datasets.get(make_user(OWNER), dataset["id"]) == dataset


def test_an_admin_sees_another_users_dataset_and_may_delete_it_but_not_change_it(trainers):
    dataset = create()
    admin = make_user(ADMIN, admin=True)

    with pytest.raises(Forbidden) as refused:
        datasets.update(admin, dataset["id"], name="Renamed")
    assert refused.value.code == "not_the_owner"
    assert datasets.get(admin, dataset["id"]) == dataset

    datasets.delete(admin, dataset["id"])
    assert datasets.list_for(admin) == []


def test_the_recipes_a_dataset_accepts_are_the_recipes_the_plugin_knows(trainers):
    from backend import recipes

    assert list(recipes.RECIPES) == ["character", "style", "object", "creature", "clothing", "place", "pose"]
    assert all(create(name=name, recipe=name)["recipe"] == name for name in recipes.RECIPES)


def seed_children(db, dataset_id, version_id):
    with db.get_cursor() as cursor:
        cursor.execute("INSERT INTO lora_trainer_dataset_items (id, dataset_id, media_ref) VALUES (?, ?, '{}')", (ULID, dataset_id))
        cursor.execute("INSERT INTO lora_trainer_dataset_versions (id, dataset_id, fingerprint) VALUES (?, ?, 'f')", (version_id, dataset_id))
    folder = paths.version_dir(paths.roots(), dataset_id, version_id)
    folder.mkdir(parents=True)
    (folder / "captions.json").write_text("{}", encoding="utf-8")


def test_deleting_a_dataset_removes_its_items_versions_row_and_folder(trainers):
    dataset = create()
    kept = create(name="Kept")
    seed_children(trainers, dataset["id"], dataset["id"])

    datasets.delete(make_user(OWNER), dataset["id"])

    assert stored_ids(trainers, "lora_trainer_datasets") == [kept["id"]]
    assert stored_ids(trainers, "lora_trainer_dataset_items") == []
    assert stored_ids(trainers, "lora_trainer_dataset_versions") == []
    assert not paths.dataset_dir(paths.roots(), dataset["id"]).exists()


def test_deleting_a_dataset_without_a_folder_works(trainers):
    dataset = create()

    datasets.delete(make_user(OWNER), dataset["id"])

    assert stored_ids(trainers, "lora_trainer_datasets") == []


def test_a_dataset_whose_version_a_run_uses_cannot_be_deleted(trainers):
    dataset = create()
    seed_children(trainers, dataset["id"], dataset["id"])
    with trainers.get_cursor() as cursor:
        cursor.execute(
            "INSERT INTO lora_trainer_runs (id, owner_user_id, dataset_version_id, base_model_id, config) VALUES (?, ?, ?, 'model', '{}')",
            (ULID, OWNER, dataset["id"]),
        )

    with pytest.raises(Conflict) as refused:
        datasets.delete(make_user(OWNER), dataset["id"])

    assert refused.value.code == "dataset_in_use"
    assert stored_ids(trainers, "lora_trainer_datasets") == [dataset["id"]]
    assert stored_ids(trainers, "lora_trainer_dataset_items") == [ULID]
    assert paths.version_dir(paths.roots(), dataset["id"], dataset["id"]).is_dir()
