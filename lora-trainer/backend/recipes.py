from dataclasses import dataclass


@dataclass(frozen=True)
class Recipe:
    id: str
    min_images: int
    advised_images: int
    duplicate_cosine: float
    blur_variance: float
    face_min_score: float
    caption_instruction: str


CHARACTER = Recipe(
    id="character",
    min_images=10,
    advised_images=15,
    duplicate_cosine=0.95,
    blur_variance=100.0,
    face_min_score=0.5,
    caption_instruction=(
        "Write a caption for this photo, to train an image model on the person in it. "
        "In one or two plain sentences, describe the pose, the framing, the clothing, the setting and the light. "
        "Do not describe the face or any permanent feature of the person, do not name the person, "
        "and do not add a trigger word or a tag. Reply with the caption only."
    ),
)
RECIPES = {CHARACTER.id: CHARACTER}
