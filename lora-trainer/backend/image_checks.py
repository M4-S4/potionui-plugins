import math
import re
import statistics
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Callable, List, Optional, Sequence

from . import caption_words, cutouts, engine_modules, people
from .preflight import BLOCKING, WARNING, Finding
from .recipes import CUTOUT, FACE, Recipe

SHARPNESS_AREA = 512 * 512
LOW_AREA_SHARE = Fraction(9, 10)
PEOPLE_COMPARED = 3


@dataclass(frozen=True)
class ImageInput:
    item_id: str
    path: Optional[Path]
    caption: str
    variants: tuple = ()


def _decode(path):
    from PIL import Image, ImageOps

    if path is None:
        return None
    try:
        with Image.open(path) as image:
            image.load()
            return ImageOps.exif_transpose(image)
    except engine_modules.data.DECODE_ERRORS:
        return None


def sharpness(image) -> float:
    import cv2
    import numpy

    gray = numpy.asarray(image.convert("L"))
    height, width = gray.shape
    scale = math.sqrt(SHARPNESS_AREA / (width * height))
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    return float(cv2.Laplacian(cv2.resize(gray, size, interpolation=cv2.INTER_AREA), cv2.CV_64F).var())


def _count_findings(count, recipe):
    if count < recipe.min_images:
        return [Finding(
            "too_few_images", BLOCKING,
            f"The dataset has {count} images; this recipe needs at least {recipe.min_images}. Add images before you launch.",
            detail={"count": count, "minimum": recipe.min_images},
        )]
    if count < recipe.advised_images:
        return [Finding(
            "few_images", WARNING,
            f"The dataset has {count} images; {recipe.advised_images} or more usually give a better likeness.",
            detail={"count": count, "advised": recipe.advised_images},
        )]
    return []


def _word_findings(text, recipe):
    found = []
    if words := caption_words.found(caption_words.QUALITY_WORDS, text):
        found.append(("quality_words", words, "rates the image instead of describing it", "Remove these words and say only what the image shows."))
    if recipe.likeness == FACE and (words := caption_words.found(caption_words.PERMANENT_TRAITS, text)):
        found.append((
            "permanent_traits", words, "describes what never changes on the person",
            "Leave it out, so that the trigger word learns it. Keep only what changes from one image to the next.",
        ))
    return found


def _caption_findings(image, trigger, recipe, prose):
    if not image.caption.strip():
        return [Finding("empty_caption", BLOCKING, "This image has no caption. Write one before you launch.", image.item_id)]
    findings = []
    for number, text in enumerate((image.caption, *image.variants)):
        subject = f"Variant {number} of this caption" if number else "This caption"
        variant = {"variant": number} if number else {}
        if re.search(rf"\b{re.escape(trigger)}\b", text, re.IGNORECASE):
            findings.append(Finding(
                "trigger_in_caption", WARNING,
                f"{subject} already holds the trigger word {trigger}, which training adds itself. Remove it so that it is not doubled.",
                image.item_id, variant,
            ))
        for code, words, problem, advice in _word_findings(text, recipe) if prose else ():
            findings.append(Finding(
                code, WARNING, f"{subject} {problem}: {', '.join(words)}. {advice}", image.item_id, {"words": words, **variant},
            ))
    return findings


def _low_resolution(width, height, buckets):
    side = math.isqrt(buckets.area)
    size = f"{side}x{side}"
    if buckets.upscale:
        return (
            f"This image is {width}x{height} pixels and is enlarged to the training size of {size} pixels, "
            "which adds no detail. Use a larger image if you have one."
        )
    return (
        f"This image is {width}x{height} pixels, under the training size of {size} pixels, "
        "so it trains at a lower resolution. Use a larger image if you have one, or turn on Upscale small images."
    )


def _picture_findings(image, picture, recipe, buckets):
    width, height = picture.size
    try:
        engine_modules.data.bucket_size(width, height, buckets)
    except ValueError:
        return [Finding(
            "image_too_small", BLOCKING,
            f"This image is {width}x{height} pixels, too small to train on: each side needs at least {buckets.step} pixels. Replace or remove it.",
            image.item_id, {"width": width, "height": height, "step": buckets.step},
        )]
    findings = []
    if width * height < LOW_AREA_SHARE * buckets.area:
        findings.append(Finding(
            "low_resolution", WARNING, _low_resolution(width, height, buckets),
            image.item_id, {"width": width, "height": height, "area": buckets.area, "upscale": buckets.upscale},
        ))
    value = sharpness(picture)
    if value < recipe.blur_variance:
        findings.append(Finding(
            "blurry_image", WARNING,
            "This image looks blurry. A sharper image teaches the details better.",
            image.item_id, {"sharpness": value, "threshold": recipe.blur_variance},
        ))
    return findings


def _cosine(left, right):
    return sum(one * other for one, other in zip(left, right))


def _alike_findings(vectors, recipe):
    if recipe.alike_cosine is None or len(vectors) < recipe.min_images:
        return []
    median = statistics.median(_cosine(vectors[one], vectors[other]) for other in range(len(vectors)) for one in range(other))
    if median < recipe.alike_cosine:
        return []
    return [Finding(
        "images_alike", WARNING,
        "The images of this dataset look alike as a whole, so the LoRA may learn their setting, clothes or framing too. "
        "Add images with other people, places and camera angles.",
        detail={"cosine": median, "threshold": recipe.alike_cosine},
    )]


def _look_findings(readable, recipe, embed_images):
    try:
        vectors = embed_images([image.path for image in readable])
    except FileNotFoundError:
        return [Finding(
            "image_embedder_missing", WARNING,
            "Near-duplicate images were not looked for: the image embedder is not on this server.",
        )]
    return [*_duplicate_findings(readable, vectors, recipe), *_alike_findings(vectors, recipe)]


def _duplicate_findings(readable, vectors, recipe):
    findings = []
    for later in range(len(readable)):
        for earlier in range(later):
            cosine = _cosine(vectors[earlier], vectors[later])
            if cosine >= recipe.duplicate_cosine:
                findings.append(Finding(
                    "near_duplicates", WARNING,
                    "This image is nearly the same as another one of the dataset. Keep the better of the two.",
                    readable[later].item_id, {"duplicate_of": readable[earlier].item_id, "cosine": cosine},
                ))
                break
    return findings


def _words(caption):
    return frozenset(re.findall(r"\w+", caption.lower()))


def _similarity_findings(images, recipe):
    compared = [(image, words) for image in images if len(words := _words(image.caption)) >= recipe.caption_min_words]
    similarities, findings = [], []
    for later, (image, words) in enumerate(compared):
        shared = [len(words & other) / len(words | other) for _, other in compared[:later]]
        similarities.extend(shared)
        closest = max(range(later), key=shared.__getitem__, default=None)
        if closest is not None and shared[closest] >= recipe.caption_similarity:
            findings.append(Finding(
                "similar_captions", WARNING,
                "This caption is nearly the same as the one of another image. Describe what is particular to this image.",
                image.item_id, {"similar_to": compared[closest][0].item_id, "similarity": shared[closest]},
            ))
    if len(compared) >= recipe.min_images and (median := statistics.median(similarities)) >= recipe.captions_median:
        findings.append(Finding(
            "captions_alike", WARNING,
            "The captions of this dataset repeat each other. Captions that each describe their own image "
            "help training tell the subject from the rest of the picture.",
            detail={"similarity": median},
        ))
    return findings


def _face_findings(readable, recipe, detect_faces):
    try:
        faces = detect_faces([image.path for image in readable], min_score=recipe.face_min_score)
    except FileNotFoundError:
        return [Finding(
            "face_model_missing", WARNING,
            "Faces were not looked for: the face detector is not on this server.",
        )]
    findings = []
    for image, found in zip(readable, faces):
        if not found:
            findings.append(Finding(
                "no_face", WARNING, "No face was found on this image. A character is learnt from images that show the face.", image.item_id,
            ))
        elif len(found) > 1:
            findings.append(Finding(
                "several_faces", WARNING,
                f"{len(found)} faces were found on this image, and training cannot tell which one is the character. "
                "Crop the image to one person or replace it.",
                image.item_id, {"count": len(found)},
            ))
    return findings


def _people_findings(readable, recipe, face_vectors):
    try:
        found = [vector for vector in face_vectors([image.path for image in readable]) if vector]
    except FileNotFoundError:
        return [Finding(
            "people_not_compared", WARNING,
            "The people on the images were not compared: the face models are not on this server.",
        )]
    same = max((sum(_cosine(one, other) >= recipe.same_face for other in found) for one in found), default=0)
    if same < PEOPLE_COMPARED or 2 * same <= len(readable):
        return []
    return [Finding(
        "same_person", WARNING,
        f"The same person seems to be on {same} of the {len(readable)} images, so the LoRA may learn that person too. Add images of other people.",
        detail={"count": same, "images": len(readable)},
    )]


def _subject_findings(readable, recipe, subject_shares):
    try:
        shares = subject_shares([image.path for image in readable])
    except FileNotFoundError:
        return [Finding(
            "matting_model_missing", WARNING,
            "The size of the subject was not looked at, and the likeness score will compare whole images, setting included: "
            "no background removal model (BiRefNet) is on this server.",
        )]
    findings = []
    for image, share in zip(readable, shares):
        if not share:
            findings.append(Finding(
                "no_subject", WARNING, "No subject stands out on this image. Use an image that shows it clearly, or crop this one around it.", image.item_id,
            ))
        elif share < recipe.min_subject_share:
            findings.append(Finding(
                "small_subject", WARNING,
                f"The subject fills about {max(1, round(100 * share))} % of this image, too little for its details to be learnt. Crop the image around it or replace it.",
                image.item_id, {"share": share, "threshold": recipe.min_subject_share},
            ))
    return findings


def check_images(
    images: Sequence[ImageInput],
    recipe: Recipe,
    trigger: str,
    buckets,
    embed_images: Callable,
    detect_faces: Callable,
    prose: bool = True,
    subject_shares: Callable = cutouts.shares,
    face_vectors: Callable = people.vectors,
) -> List[Finding]:
    findings = _count_findings(len(images), recipe)
    readable = []
    for image in images:
        picture = _decode(image.path)
        if picture is None:
            findings.append(Finding(
                "unreadable_image", BLOCKING,
                "This image is missing or cannot be read as an image. Replace it or remove it from the dataset.",
                image.item_id,
            ))
        else:
            readable.append(image)
            findings.extend(_picture_findings(image, picture, recipe, buckets))
        findings.extend(_caption_findings(image, trigger, recipe, prose))
    if prose:
        findings.extend(_similarity_findings(images, recipe))
    if readable:
        findings.extend(_look_findings(readable, recipe, embed_images))
        if recipe.likeness == FACE:
            findings.extend(_face_findings(readable, recipe, detect_faces))
        if recipe.likeness == CUTOUT:
            findings.extend(_subject_findings(readable, recipe, subject_shares))
        if recipe.shows_people:
            findings.extend(_people_findings(readable, recipe, face_vectors))
    return findings
