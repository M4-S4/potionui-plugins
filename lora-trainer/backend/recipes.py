from dataclasses import dataclass, replace

from .engine_modules import config

SUBJECT = "subject"
FACE = "face"
IMAGE = "image"
CUTOUT = "cutout"
JUDGE = "judge"
SMALL_SUBJECT = 0.05
WHOLE_OUTFIT = (
    "When the {class_word} is a whole outfit, such as a costume or a uniform, everything the person wears belongs to it, headwear, jewelry, belt, stockings and shoes included: mention none of it. "
)
SAME_FACE = 0.35
ALIKE = 0.87
PERSON_CONSENT = "The person shown in the images of this dataset agreed to have a LoRA trained on their likeness."
PERSON_MISSING = "Confirm that the person in the images agreed to this training"
RIGHTS_CONSENT = "I may use the images of this dataset to train a LoRA on them."
RIGHTS_MISSING = "Confirm that you may train on these images"
SHOWN = ("id", "label", "advice", "captions_describe", "class_hint", "consent", "consent_missing", "likeness", "shows_people")


@dataclass(frozen=True)
class Recipe:
    id: str
    label: str
    advice: str
    captions_describe: str
    class_hint: str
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
    step_images: int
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
    consent: str = RIGHTS_CONSENT
    consent_missing: str = RIGHTS_MISSING
    min_subject_share: float = 0.0
    shows_people: bool = False
    same_face: float = SAME_FACE
    alike_cosine: float | None = None
    tuned_like: str | None = None
    preservation: float = 0.0

    def prompts(self, subject):
        return [template.format_map({SUBJECT: subject}) for template in self.sample_prompts]

    def shown(self):
        return {name: getattr(self, name) for name in SHOWN}

    @property
    def needs_faces(self):
        return self.likeness == FACE or self.shows_people

    def settings_of(self, adapter):
        settings = adapter.recipe_settings
        return settings.get(self.id, settings.get(self.tuned_like, {}))


JSON_SHAPE = (
    'Reply with one JSON object and nothing around it. Its keys, in this order: "high_level_description", one or two sentences that sum up the picture; '
    '"style_description", an object with "aesthetics", "lighting", then "photo" and "medium" for a photograph, or "medium" and "art_style" for anything drawn or rendered; '
    '"compositional_deconstruction", an object with "background", the setting on its own, then "elements", a list of '
    '{"type": "obj", "desc": ...} for each person or thing and {"type": "text", "text": ..., "desc": ...} for lettering. '
)


CHARACTER = Recipe(
    id="character",
    label="Character",
    advice="Learns one person. Add 15 images or more that show the face, with varied poses, clothes, places and light.",
    captions_describe="the pose, framing, clothing, setting and light",
    class_hint="What the subject is, such as woman, man or person.",
    min_images=10,
    advised_images=15,
    duplicate_cosine=0.95,
    caption_similarity=0.8,
    captions_median=0.5,
    caption_min_words=6,
    blur_variance=100.0,
    face_min_score=0.6,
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
    optimizer=config.ADAMW,
    weight_decay=0.0,
    scheduler=config.CONSTANT,
    warmup_steps=0,
    max_steps=900,
    step_images=17,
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
    consent=PERSON_CONSENT,
    consent_missing=PERSON_MISSING,
)
STYLE = replace(
    CHARACTER,
    id="style",
    label="Style",
    advice="Learns a way of drawing, painting or photographing. Add 20 images or more of varied subjects, all in that style.",
    captions_describe="the subjects, their pose, the setting and the framing",
    class_hint="What the style is, such as painting, illustration or photo.",
    advised_images=20,
    max_steps=1500,
    step_images=20,
    caption_instruction=(
        "Write three different captions for this image, to train an image model on its visual style. "
        "Each caption is one or two plain sentences that describe what the image shows: the subjects, their pose, the setting and the framing, "
        "in other words than the other captions. "
        "Do not describe the style, the medium, the technique, the palette or the brushwork, nor the patterns, the lines or the hatching the picture is made with, "
        "nor any frame, border or margin around it, do not name an artist, "
        "and do not add a trigger word or a tag. Separate the captions with an empty line and reply with the captions only."
    ),
    tag_instruction=(
        "Write the Danbooru tags of this image, to train an image model on its visual style. "
        "Reply with one line of lowercase tags separated by commas, with spaces and not underscores inside a tag. "
        "Start with the number of characters, such as 1girl, 1boy or no humans, then tag the subjects, their pose, their clothing, the setting and the framing. "
        "Do not tag the style, the medium, the technique, the palette, the artist, the patterns, the lines or the hatching the picture is made with, "
        "nor any frame, border or margin around it, "
        "do not write a quality or score tag, and do not add a trigger word or a sentence."
    ),
    json_instruction=(
        "Write the caption of this image, to train an image model on its visual style. " + JSON_SHAPE
        + 'Fill "style_description" with the lighting only. '
        "Do not describe the style, the medium, the technique, the palette, the patterns, the lines or the hatching the picture is made with, "
        "nor any frame, border or margin around it, in any value, do not name an artist, and do not add a trigger word."
    ),
    flip=True,
    sample_prompts=(
        "{subject}, a lighthouse on a rocky coast at dusk, waves breaking below",
        "{subject}, an old fisherman in a knitted sweater mending a net on a pier",
    ),
    likeness=IMAGE,
    consent=RIGHTS_CONSENT,
    consent_missing=RIGHTS_MISSING,
)
OBJECT = replace(
    CHARACTER,
    id="object",
    label="Object",
    advice="Learns one thing. Add 15 images or more of that same thing, from varied angles and in varied places.",
    captions_describe="the angle, framing, setting, light and what else is in the picture",
    class_hint="What the object is, such as bag, chair or car.",
    max_steps=1200,
    step_images=15,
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
    likeness=CUTOUT,
    min_subject_share=SMALL_SUBJECT,
    consent=RIGHTS_CONSENT,
    consent_missing=RIGHTS_MISSING,
)
CREATURE = replace(
    CHARACTER,
    id="creature",
    label="Animal",
    advice="Learns one animal or one invented creature. Add 15 images or more of that same one, large enough in the image, with varied positions, places and light.",
    captions_describe="the position, framing, setting, light and what is around the animal",
    class_hint="What the animal is, such as cat, dog or dragon.",
    caption_instruction=(
        "Write three different captions for this image, to train an image model on the animal or creature in it. "
        "Each caption is one or two plain sentences that describe its position, what it is doing, the framing, the setting, the light and what is around it, "
        "in other words than the other captions. "
        "Do not describe the coat, the colors, the markings, the breed or any permanent feature of the animal or creature, do not name it, "
        "and do not add a trigger word or a tag. Separate the captions with an empty line and reply with the captions only."
    ),
    tag_instruction=(
        "Write the Danbooru tags of this image, to train an image model on the animal or creature in it. "
        "Reply with one line of lowercase tags separated by commas, with spaces and not underscores inside a tag. "
        "Start with no humans, or with the number of people when there are some, such as 1girl or 1boy, "
        "then tag the position, what it is doing, the framing, the setting, the light and what is around it. "
        "Do not tag the species, the breed, the coat, the colors, the markings or any permanent feature of the animal or creature, do not name it, "
        "do not write a quality or score tag, and do not add a trigger word or a sentence."
    ),
    json_instruction=(
        "Write the caption of this image, to train an image model on the animal or creature in it. " + JSON_SHAPE
        + "Do not describe the coat, the colors, the markings, the breed or any permanent feature of the animal or creature in any value, do not name it, and do not add a trigger word."
    ),
    sample_prompts=(
        "{subject}, close-up portrait, lying on a sofa in a living room, soft window light",
        "{subject}, full body, running across a meadow on a sunny day",
    ),
    likeness=CUTOUT,
    consent=RIGHTS_CONSENT,
    consent_missing=RIGHTS_MISSING,
    min_subject_share=SMALL_SUBJECT,
    tuned_like=CHARACTER.id,
)
CLOTHING = replace(
    OBJECT,
    id="clothing",
    label="Clothing",
    advice="Learns one outfit or one accessory. Add 15 images or more of that same one, worn by several people, with varied positions, places and light.",
    captions_describe="the person who wears it, their position, the setting, the light, and the other clothes unless you train a whole outfit",
    class_hint="What the clothing is, such as dress, jacket or sneakers, or costume for a whole outfit.",
    caption_instruction=(
        "Write three different captions for this photo, to train an image model on one piece of clothing or accessory in it, the {class_word}. "
        "Each caption is one or two plain sentences that describe the person who wears it, with their hair and their look, their position, the setting and the light, "
        "and the other clothes when the {class_word} is a single garment or accessory, in other words than the other captions. " + WHOLE_OUTFIT
        + "Do not describe the cut, the colors, the fabric, the pattern or the logo of the {class_word}, do not name its brand, "
        "and do not add a trigger word or a tag. Separate the captions with an empty line and reply with the captions only."
    ),
    tag_instruction=(
        "Write the Danbooru tags of this image, to train an image model on one piece of clothing or accessory in it, the {class_word}. "
        "Reply with one line of lowercase tags separated by commas, with spaces and not underscores inside a tag. "
        "Start with the number of characters, such as 1girl, 1boy or no humans, "
        "then tag the hair, the eyes and the look of the person who wears it, the pose, the framing, the setting and the light, and the other clothes when the {class_word} is a single garment or accessory. " + WHOLE_OUTFIT
        + "Do not tag the {class_word}, its cut, its colors, its fabric, its pattern or its logo, do not name its brand, "
        "do not write a quality or score tag, and do not add a trigger word or a sentence."
    ),
    json_instruction=(
        "Write the caption of this image, to train an image model on one piece of clothing or accessory in it, the {class_word}. " + JSON_SHAPE
        + "Describe the person who wears it, and the other clothes when the {class_word} is a single garment or accessory. " + WHOLE_OUTFIT
        + "Do not describe the cut, the colors, the fabric, the pattern or the logo of the {class_word} in any value, do not name its brand, and do not add a trigger word."
    ),
    sample_prompts=(
        "{subject} worn by a woman with short red hair, full-body shot, walking down a city street in daylight",
        "{subject} alone on a mannequin in a shop window, evening light",
    ),
    shows_people=True,
    tuned_like=OBJECT.id,
)
PLACE = replace(
    STYLE,
    id="place",
    label="Place",
    advice="Learns one room, street or landscape. Add 20 images or more of that same place, from varied viewpoints, at varied hours and with few people.",
    captions_describe="the viewpoint, framing, hour, weather, light, and the people and things that move",
    class_hint="What the place is, such as kitchen, street or forest.",
    caption_instruction=(
        "Write three different captions for this image, to train an image model on the place it shows. "
        "Each caption is one or two plain sentences that describe the viewpoint, the framing, the hour, the weather, the light, and the people and things that are only passing, "
        "in other words than the other captions. "
        "Do not describe the architecture, the furniture, the materials or the colors of the place, do not name it, "
        "and do not add a trigger word or a tag. Separate the captions with an empty line and reply with the captions only."
    ),
    tag_instruction=(
        "Write the Danbooru tags of this image, to train an image model on the place it shows. "
        "Reply with one line of lowercase tags separated by commas, with spaces and not underscores inside a tag. "
        "Start with no humans, or with the number of people when there are some, such as 1girl or 1boy, "
        "then tag the viewpoint, the framing, the hour, the weather, the light, and the people and things that are only passing. "
        "Do not tag the architecture, the furniture, the materials or the colors of the place, do not name it, "
        "do not write a quality or score tag, and do not add a trigger word or a sentence."
    ),
    json_instruction=(
        "Write the caption of this image, to train an image model on the place it shows. " + JSON_SHAPE
        + 'Keep "background" to the hour, the weather and the light. '
        "Do not describe the architecture, the furniture, the materials or the colors of the place in any value, do not name it, and do not add a trigger word."
    ),
    flip=False,
    sample_prompts=(
        "{subject}, wide shot at night in the rain, empty",
        "{subject}, a man reading a book there, morning light",
    ),
    tuned_like=STYLE.id,
)
POSE = replace(
    OBJECT,
    id="pose",
    label="Pose",
    advice="Learns one pose, gesture or action. Add 20 images or more of it, each with another person, other clothes and another place.",
    captions_describe="the person, their clothes, the setting, the camera angle and the light",
    class_hint="What the pose or action is, such as handshake, jump or yoga pose.",
    advised_images=20,
    caption_instruction=(
        "Write three different captions for this image, to train an image model on the pose or action in it. "
        "Each caption is one or two plain sentences that describe the person, their hair and their clothes, the setting, the camera angle and the light, "
        "in other words than the other captions. "
        "Do not describe the position of the body, the arms, the legs or the hands, the gesture or the action, do not name the person or the pose, "
        "and do not add a trigger word or a tag. Separate the captions with an empty line and reply with the captions only."
    ),
    tag_instruction=(
        "Write the Danbooru tags of this image, to train an image model on the pose or action in it. "
        "Reply with one line of lowercase tags separated by commas, with spaces and not underscores inside a tag. "
        "Start with the number of characters, such as 1girl, 1boy or no humans, then tag the hair, the eyes, the clothing, the setting, the camera angle and the light. "
        "Do not tag the pose, the gesture, the action or the position of the body, the arms, the legs or the hands, do not name the character or the series, "
        "do not write a quality or score tag, and do not add a trigger word or a sentence."
    ),
    json_instruction=(
        "Write the caption of this image, to train an image model on the pose or action in it. " + JSON_SHAPE
        + "Do not describe the position of the body, the arms, the legs or the hands, the gesture or the action in any value, do not name the person or the pose, and do not add a trigger word."
    ),
    sample_prompts=(
        "{subject}, an old man in a suit in a library, full-body shot",
        "{subject}, a young woman in sportswear on a beach, full-body shot",
    ),
    likeness=JUDGE,
    min_subject_share=0.0,
    shows_people=True,
    alike_cosine=ALIKE,
    tuned_like=OBJECT.id,
)
RECIPES = {recipe.id: recipe for recipe in (CHARACTER, STYLE, OBJECT, CREATURE, CLOTHING, PLACE, POSE)}
