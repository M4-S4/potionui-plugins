import pytest
from backend.recipes import CHARACTER, CREATURE, CUTOUT, FACE, IMAGE, OBJECT, RECIPES, STYLE
from backend.tuning import tuned
from engine.families import FAMILIES, get


def test_the_page_is_told_what_it_shows_of_each_type_and_nothing_else():
    shown = [recipe.shown() for recipe in RECIPES.values()]

    assert [(entry["id"], entry["label"], entry["likeness"]) for entry in shown] == [
        ("character", "Character", FACE), ("style", "Style", IMAGE), ("object", "Object", CUTOUT), ("creature", "Animal", CUTOUT),
    ]
    assert all(all(isinstance(value, str) and value for value in entry.values()) for entry in shown)
    assert {tuple(entry) for entry in shown} == {("id", "label", "advice", "captions_describe", "class_hint", "consent", "consent_missing", "likeness")}


def test_only_the_type_about_a_person_asks_for_their_agreement():
    assert [recipe.id for recipe in RECIPES.values() if "agreed" in recipe.consent] == ["character"]


@pytest.mark.parametrize("family", list(FAMILIES))
def test_an_animal_trains_with_the_settings_each_family_gives_a_character(family):
    animal, person = (tuned(recipe, get(family), 17) for recipe in (CREATURE, CHARACTER))

    assert (animal.max_steps, animal.learning_rate, animal.rank, animal.alpha) == (person.max_steps, person.learning_rate, person.rank, person.alpha)
    assert animal.flip is False


def test_a_type_with_its_own_settings_in_a_family_does_not_take_those_of_another():
    from types import SimpleNamespace

    adapter = SimpleNamespace(recipe_settings={"character": {"rank": 4}, "creature": {"rank": 8}})

    assert [recipe.settings_of(adapter) for recipe in (CHARACTER, CREATURE, STYLE, OBJECT)] == [{"rank": 4}, {"rank": 8}, {}, {}]


def test_the_captions_of_an_animal_leave_out_what_the_lora_must_learn():
    for instruction in (CREATURE.caption_instruction, CREATURE.tag_instruction, CREATURE.json_instruction):
        assert all(word in instruction for word in ("coat", "markings", "breed", "trigger word"))
