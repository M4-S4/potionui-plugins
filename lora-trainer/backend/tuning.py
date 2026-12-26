import math
from dataclasses import replace

LONGEST = 2


def tuned(recipe, adapter, images):
    recipe = replace(recipe, **recipe.settings_of(adapter))
    growth = min(math.sqrt(max(images, recipe.min_images) / recipe.step_images), LONGEST)
    periods = max(1, round(recipe.max_steps * growth / recipe.checkpoint_every))
    return replace(recipe, max_steps=periods * recipe.checkpoint_every)


def basis(recipe, adapter, images) -> dict:
    return {
        "images": images,
        "reference_images": recipe.step_images,
        "reference_steps": recipe.settings_of(adapter).get("max_steps", recipe.max_steps),
    }
