from dataclasses import dataclass, replace

if __name__.count(".") >= 2:
    from ..engine.config import ADAMW, CONSTANT
else:
    from engine.config import ADAMW, CONSTANT

SUBJECT = "subject"
FACE = "face"
IMAGE = "image"


@dataclass(frozen=True)
class Recipe:
    id: str
    min_images: int
    advised_images: int
    duplicate_cosine: float
    caption_similarity: float
    captions_median: float
    caption_min_words: int
    blur_variance: float
    face_min_score: float
    caption_instruction: str
    tag_instruction: str
    json_instruction: str
    rank: int
    alpha: float
    learning_rate: float
    optimizer: str
    weight_decay: float
    scheduler: str
    warmup_steps: int
    max_steps: int
    checkpoint_every: int
    sample_every: int
    batch_size: int
    grad_accumulation: int
    keep_optimizer: bool
    caption_dropout: float
    extra_sides: tuple
    flip: bool
    sample_prompts: tuple
    likeness: str = FACE

    def prompts(self, subject):
        return [template.format_map({SUBJECT: subject}) for template in self.sample_prompts]


JSON_SHAPE = (
    'Reply with one JSON object and nothing around it. Its keys, in this order: "high_level_description", one or two sentences that sum up the picture; '
    '"style_description", an object with "aesthetics", "lighting", then "photo" and "medium" for a photograph, or "medium" and "art_style" for anything drawn or rendered; '
    '"compositional_deconstruction", an object with "background", the setting on its own, then "elements", a list of '
    '{"type": "obj", "desc": ...} for each person or thing and {"type": "text", "text": ..., "desc": ...} for lettering. '
)


CHARACTER = Recipe(
    id="character",
    min_images=10,
    advised_images=15,
    duplicate_cosine=0.95,
    caption_similarity=0.8,
    captions_median=0.5,
    caption_min_words=6,
    blur_variance=100.0,
    face_min_score=0.5,
    caption_instruction=(
        "Write three different captions for this photo, to train an image model on the person in it. "
        "Each caption is one or two plain sentences that describe the pose, the framing, the clothing, the setting and the light, "
        "in other words than the other captions. "
        "Do not describe the face or any permanent feature of the person, do not name the person, "
        "and do not add a trigger word or a tag. Separate the captions with an empty line and reply with the captions only."
    ),
    tag_instruction=(
        "Write the Danbooru tags of this image, to train an image model on the character in it. "
        "Reply with one line of lowercase tags separated by commas, with spaces and not underscores inside a tag. "
        "Start with the number of characters, such as 1girl, 1boy or no humans, then tag the pose, the expression, the framing, the clothing, the setting and the light. "
        "Do not tag the hair, the eyes, the skin or any permanent feature of the character, do not name the character or the series, "
        "do not write a quality or score tag, and do not add a trigger word or a sentence."
    ),
    json_instruction=(
        "Write the caption of this image, to train an image model on the person in it. " + JSON_SHAPE
        + 'Do not describe the face or any permanent feature of the person in any value, do not name the person, and do not add a trigger word.'
    ),
    rank=16,
    alpha=16.0,
    learning_rate=1e-4,
    optimizer=ADAMW,
    weight_decay=0.0,
    scheduler=CONSTANT,
    warmup_steps=0,
    max_steps=900,
    checkpoint_every=300,
    sample_every=300,
    batch_size=1,
    grad_accumulation=1,
    keep_optimizer=False,
    caption_dropout=0.05,
    extra_sides=(768,),
    flip=False,
    sample_prompts=(
        "{subject}, head-and-shoulders portrait facing the camera, in an office with large windows and cool daylight",
        "{subject}, full-body shot, walking in a park on a sunny day",
    ),
)
UNMEASURED = replace(CHARACTER, alpha=1.0, max_steps=1800, caption_dropout=0.0, extra_sides=())
STYLE = replace(
    UNMEASURED,
    id="style",
    advised_images=20,
    caption_instruction=(
        "Write three different captions for this image, to train an image model on its visual style. "
        "Each caption is one or two plain sentences that describe what the image shows: the subjects, their pose, the setting and the framing, "
        "in other words than the other captions. "
        "Do not describe the style, the medium, the technique, the palette or the brushwork, do not name an artist, "
        "and do not add a trigger word or a tag. Separate the captions with an empty line and reply with the captions only."
    ),
    tag_instruction=(
        "Write the Danbooru tags of this image, to train an image model on its visual style. "
        "Reply with one line of lowercase tags separated by commas, with spaces and not underscores inside a tag. "
        "Start with the number of characters, such as 1girl, 1boy or no humans, then tag the subjects, their pose, their clothing, the setting and the framing. "
        "Do not tag the style, the medium, the technique, the palette or the artist, "
        "do not write a quality or score tag, and do not add a trigger word or a sentence."
    ),
    json_instruction=(
        "Write the caption of this image, to train an image model on its visual style. " + JSON_SHAPE
        + 'Fill "style_description" with the lighting only, leave the style, the medium, the technique and the palette out of every value, do not name an artist, and do not add a trigger word.'
    ),
    flip=True,
    sample_prompts=(
        "{subject}, a lighthouse on a rocky coast at dusk, waves breaking below",
        "{subject}, an old fisherman in a knitted sweater mending a net on a pier",
    ),
    likeness=IMAGE,
)
OBJECT = replace(
    UNMEASURED,
    id="object",
    caption_instruction=(
        "Write three different captions for this photo, to train an image model on the object in it. "
        "Each caption is one or two plain sentences that describe the angle, the framing, the setting, the light and what else is in the picture, "
        "in other words than the other captions. "
        "Do not describe the shape, the colors, the material, the text or the logo of the object, do not name its brand or model, "
        "and do not add a trigger word or a tag. Separate the captions with an empty line and reply with the captions only."
    ),
    tag_instruction=(
        "Write the Danbooru tags of this image, to train an image model on the object in it. "
        "Reply with one line of lowercase tags separated by commas, with spaces and not underscores inside a tag. "
        "Start with the number of characters, such as 1girl, 1boy or no humans, then tag the angle, the framing, the setting, the light and what else is in the picture. "
        "Do not tag the shape, the colors, the material, the text or the logo of the object, do not name its brand or model, "
        "do not write a quality or score tag, and do not add a trigger word or a sentence."
    ),
    json_instruction=(
        "Write the caption of this image, to train an image model on the object in it. " + JSON_SHAPE
        + 'Do not describe the shape, the colors, the material, the text or the logo of the object in any value, do not name its brand or model, and do not add a trigger word.'
    ),
    sample_prompts=(
        "{subject} on a wooden kitchen table, soft morning light, close-up",
        "{subject} held in a hand on a busy city street, evening",
    ),
    likeness=IMAGE,
)
RECIPES = {recipe.id: recipe for recipe in (CHARACTER, STYLE, OBJECT)}
