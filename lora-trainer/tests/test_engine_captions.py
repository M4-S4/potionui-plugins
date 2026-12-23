import json

from engine.captions import class_text, named

HEADLINE = "high_level_description"
CAPTION = {HEADLINE: "A smile in a café.", "style_description": {"lighting": "daylight"}, "compositional_deconstruction": {"background": "a park", "elements": []}}


def test_a_plain_caption_starts_with_both_words_and_loses_only_the_trigger_for_the_class_alone():
    text = named("smiling in a park", "kzeya", "woman")

    assert text == "kzeya woman, smiling in a park"
    assert class_text(text, "kzeya") == "woman, smiling in a park"


def test_a_json_caption_takes_the_words_inside_its_first_sentence_and_stays_json_with_its_other_keys_in_order():
    text = named(json.dumps(CAPTION), "kzeya", "woman")

    assert json.loads(text) == {**CAPTION, HEADLINE: "kzeya woman, A smile in a café."}
    assert list(json.loads(text)) == list(CAPTION)
    assert "café" in text and "\n" not in text
    assert json.loads(class_text(text, "kzeya"))[HEADLINE] == "woman, A smile in a café."


def test_json_that_is_not_a_caption_is_read_as_plain_words():
    for text in ('{"a": 1}', "[1]", "{smile}", json.dumps({HEADLINE: "no composition"})):
        assert named(text, "kzeya", "woman") == f"kzeya woman, {text}"
