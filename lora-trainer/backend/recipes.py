from dataclasses import dataclass

if __name__.count(".") >= 2:
    from ..engine.config import ADAMW, CONSTANT
else:
    from engine.config import ADAMW, CONSTANT

SUBJECT = "subject"


@dataclass(frozen=True)
class Recipe:
    id: str
    min_images: int
    advised_images: int
    duplicate_cosine: float
    blur_variance: float
    face_min_score: float
    caption_instruction: str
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
    flip: bool
    sample_prompts: tuple

    def prompts(self, subject):
        return [template.format_map({SUBJECT: subject}) for template in self.sample_prompts]


CHARACTER = Recipe(
    id="character",
    min_images=10,
    advised_images=15,
    duplicate_cosine=0.95,
    blur_variance=100.0,
    face_min_score=0.5,
    caption_instruction=(
        "Write three different captions for this photo, to train an image model on the person in it. "
        "Each caption is one or two plain sentences that describe the pose, the framing, the clothing, the setting and the light, "
        "in other words than the other captions. "
        "Do not describe the face or any permanent feature of the person, do not name the person, "
        "and do not add a trigger word or a tag. Separate the captions with an empty line and reply with the captions only."
    ),
    rank=16,
    alpha=1.0,
    learning_rate=1e-4,
    optimizer=ADAMW,
    weight_decay=0.0,
    scheduler=CONSTANT,
    warmup_steps=0,
    max_steps=1800,
    checkpoint_every=300,
    sample_every=300,
    batch_size=1,
    grad_accumulation=1,
    keep_optimizer=False,
    caption_dropout=0.0,
    flip=False,
    sample_prompts=(
        "{subject}, head-and-shoulders portrait facing the camera, in an office with large windows and cool daylight",
        "{subject}, full-body shot, walking in a park on a sunny day",
    ),
)
RECIPES = {CHARACTER.id: CHARACTER}
