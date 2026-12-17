from dataclasses import dataclass


@dataclass(frozen=True)
class Recipe:
    id: str
    min_images: int
    advised_images: int
    duplicate_cosine: float
    blur_variance: float
    face_min_score: float


CHARACTER = Recipe(
    id="character",
    min_images=10,
    advised_images=15,
    duplicate_cosine=0.95,
    blur_variance=100.0,
    face_min_score=0.5,
)
RECIPES = {CHARACTER.id: CHARACTER}
