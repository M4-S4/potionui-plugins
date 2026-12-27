import pytest
from backend.recipes import CHARACTER, CLOTHING, CREATURE, CUTOUT, FACE, IMAGE, JUDGE, OBJECT, PLACE, POSE, RECIPES, STYLE
from backend.tuning import tuned
from engine.families import FAMILIES, get


def test_the_page_is_told_what_it_shows_of_each_type_and_nothing_else():
    shown = [recipe.shown() for recipe in RECIPES.values()]

    assert [(entry["id"], entry["label"], entry["likeness"]) for entry in shown] == [
        ("character", "Character", FACE), ("style", "Style", IMAGE), ("object", "Object", CUTOUT), ("creature", "Animal", CUTOUT),
        ("clothing", "Clothing", CUTOUT), ("place", "Place", IMAGE), ("pose", "Pose", JUDGE),
    ]
    assert [entry["id"] for entry in shown if entry.pop("shows_people")] == ["clothing", "pose"]
    assert all(all(isinstance(value, str) and value for value in entry.values()) for entry in shown)
    assert {tuple(entry) for entry in shown} == {("id", "label", "advice", "captions_describe", "class_hint", "consent", "consent_missing", "likeness")}


def test_only_the_type_about_a_person_asks_for_their_agreement():
    assert [recipe.id for recipe in RECIPES.values() if "agreed" in recipe.consent] == ["character"]


@pytest.mark.parametrize("family", list(FAMILIES))
@pytest.mark.parametrize("newer, older", [(CREATURE, CHARACTER), (CLOTHING, OBJECT), (PLACE, STYLE), (POSE, OBJECT)])
def test_a_newer_type_trains_with_the_settings_each_family_gives_an_older_one_and_without_mirror(family, newer, older):
    new, old = (tuned(recipe, get(family), 17) for recipe in (newer, older))

    assert (new.max_steps, new.learning_rate, new.rank, new.alpha) == (old.max_steps, old.learning_rate, old.rank, old.alpha)
    assert new.flip is False


def test_every_type_but_character_holds_the_class_word_to_the_base_model_on_moss_only():
    held = [(recipe.id, family) for recipe in RECIPES.values() for family in FAMILIES if tuned(recipe, get(family), 17).preservation]

    assert held == [(recipe, "moss_image") for recipe in ("style", "object", "creature", "clothing", "place", "pose")]


def test_a_type_with_its_own_settings_in_a_family_does_not_take_those_of_another():
    from types import SimpleNamespace

    adapter = SimpleNamespace(recipe_settings={"character": {"rank": 4}, "creature": {"rank": 8}})

    assert [recipe.settings_of(adapter) for recipe in (CHARACTER, CREATURE, STYLE, OBJECT)] == [{"rank": 4}, {"rank": 8}, {}, {}]


@pytest.mark.parametrize("recipe, words", [
    (STYLE, ("style", "medium", "technique", "palette", "patterns", "lines", "hatching", "frame", "border", "margin", "artist")),
    (CREATURE, ("coat", "markings", "breed")),
    (CLOTHING, ("cut", "fabric", "pattern", "logo", "brand", "{class_word}")),
    (PLACE, ("architecture", "furniture", "materials", "colors")),
    (POSE, ("position of the body", "gesture", "action")),
])
def test_the_captions_of_a_type_leave_out_what_the_lora_must_learn(recipe, words):
    for instruction in (recipe.caption_instruction, recipe.tag_instruction, recipe.json_instruction):
        silent = instruction[instruction.rindex("Do not "):]
        assert all(word in silent for word in (*words, "trigger word"))


def test_the_captions_of_a_whole_outfit_leave_out_its_accessories_and_those_of_one_garment_tell_the_other_clothes():
    for instruction in (CLOTHING.caption_instruction, CLOTHING.tag_instruction, CLOTHING.json_instruction):
        whole = instruction[instruction.index("whole outfit"):instruction.rindex("Do not ")]
        assert all(word in whole for word in ("headwear", "jewelry", "shoes", "mention none of it"))
        assert "the other clothes when the {class_word} is a single garment or accessory" in instruction
        assert "rest of the outfit" not in instruction
