import json

HEADLINE = "high_level_description"
COMPOSITION = "compositional_deconstruction"
UNCONDITIONAL = ""


def structured(text):
    try:
        found = json.loads(text)
    except ValueError:
        return None
    if isinstance(found, dict) and isinstance(found.get(HEADLINE), str) and isinstance(found.get(COMPOSITION), dict):
        return found
    return None


def one_line(caption):
    return json.dumps(caption, ensure_ascii=False)


def _edited(text, edit):
    caption = structured(text)
    return edit(text) if caption is None else one_line({**caption, HEADLINE: edit(caption[HEADLINE])})


def named(text, trigger, class_word):
    return _edited(text, lambda words: f"{trigger} {class_word}, {words}")


def class_text(text, trigger):
    return _edited(text, lambda words: words.removeprefix(f"{trigger} "))


def run_texts(config, items):
    captions = [text for item in items for text in (item.caption, *item.variants)]
    classes = [class_text(text, config.dataset.trigger) for text in captions] if config.training.preservation else []
    return dict.fromkeys([*captions, *classes, UNCONDITIONAL, *config.samples.prompts])
