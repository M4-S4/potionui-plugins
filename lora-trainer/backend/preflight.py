import math
import re
import statistics
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Callable, List, Optional, Sequence

from . import compat
from .recipes import FACE, Recipe

BLOCKING = "blocking"
WARNING = "warning"
SHARPNESS_AREA = 512 * 512
GIGABYTE = 10**9
LOW_AREA_SHARE = Fraction(9, 10)
TRAINING = "Training"
DRAWING = "Drawing the samples"
NO_GPU = "This server has no graphics card that training can use."


@dataclass(frozen=True)
class ImageInput:
    item_id: str
    path: Optional[Path]
    caption: str
    variants: tuple = ()


@dataclass(frozen=True)
class Finding:
    code: str
    severity: str
    message: str
    item_id: Optional[str] = None
    detail: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Summary:
    findings: tuple
    can_launch: bool


def summarize(findings: Sequence[Finding]) -> Summary:
    findings = tuple(findings)
    return Summary(findings, all(finding.severity != BLOCKING for finding in findings))


def _engine_data():
    if __name__.count(".") >= 2:
        from ..engine import data
    else:
        from engine import data
    return data


def _decode(path, data):
    from PIL import Image, ImageOps

    if path is None:
        return None
    try:
        with Image.open(path) as image:
            image.load()
            return ImageOps.exif_transpose(image)
    except data.DECODE_ERRORS:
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


def _caption_findings(image, trigger):
    if not image.caption.strip():
        return [Finding("empty_caption", BLOCKING, "This image has no caption. Write one before you launch.", image.item_id)]
    findings = []
    for number, text in enumerate((image.caption, *image.variants)):
        if re.search(rf"\b{re.escape(trigger)}\b", text, re.IGNORECASE):
            subject = f"Variant {number} of this caption" if number else "This caption"
            findings.append(Finding(
                "trigger_in_caption", WARNING,
                f"{subject} already holds the trigger word {trigger}, which training adds itself. Remove it so that it is not doubled.",
                image.item_id, {"variant": number} if number else {},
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


def _picture_findings(image, picture, recipe, buckets, data):
    width, height = picture.size
    try:
        data.bucket_size(width, height, buckets)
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


def _duplicate_findings(readable, recipe, embed_images):
    try:
        vectors = embed_images([image.path for image in readable])
    except FileNotFoundError:
        return [Finding(
            "image_embedder_missing", WARNING,
            "Near-duplicate images were not looked for: the image embedder is not on this server.",
        )]
    findings = []
    for later in range(len(readable)):
        for earlier in range(later):
            cosine = sum(left * right for left, right in zip(vectors[earlier], vectors[later]))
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


def check_images(
    images: Sequence[ImageInput],
    recipe: Recipe,
    trigger: str,
    buckets,
    embed_images: Callable,
    detect_faces: Callable,
    compare_captions: bool = True,
) -> List[Finding]:
    data = _engine_data()
    findings = _count_findings(len(images), recipe)
    readable = []
    for image in images:
        picture = _decode(image.path, data)
        if picture is None:
            findings.append(Finding(
                "unreadable_image", BLOCKING,
                "This image is missing or cannot be read as an image. Replace it or remove it from the dataset.",
                image.item_id,
            ))
        else:
            readable.append(image)
            findings.extend(_picture_findings(image, picture, recipe, buckets, data))
        findings.extend(_caption_findings(image, trigger))
    if compare_captions:
        findings.extend(_similarity_findings(images, recipe))
    if readable:
        findings.extend(_duplicate_findings(readable, recipe, embed_images))
        if recipe.likeness == FACE:
            findings.extend(_face_findings(readable, recipe, detect_faces))
    return findings


def check_weights(accepts: Callable, path: Path) -> List[Finding]:
    try:
        accepts(path)
    except Exception as error:
        return [Finding("weights_refused", BLOCKING, f"The base model cannot be trained on: {error}")]
    return []


def check_disk(free_bytes: int, needed_bytes: int) -> List[Finding]:
    if free_bytes >= needed_bytes:
        return []
    return [Finding(
        "not_enough_disk", BLOCKING,
        f"The run needs about {needed_bytes / GIGABYTE:.1f} GB of disk space and {free_bytes / GIGABYTE:.1f} GB are free. Free some space first.",
        detail={"free_bytes": free_bytes, "needed_bytes": needed_bytes},
    )]


def check_quota(used_bytes: int, needed_bytes: int, quota_gb: float) -> List[Finding]:
    if used_bytes + needed_bytes <= quota_gb * GIGABYTE:
        return []
    return [Finding(
        "over_disk_quota", BLOCKING,
        f"The run needs about {needed_bytes / GIGABYTE:.1f} GB and the trainer already uses {used_bytes / GIGABYTE:.1f} GB "
        f"of its {quota_gb} GB quota. Delete old runs or datasets, or ask an administrator to raise the quota.",
        detail={"used_bytes": used_bytes, "needed_bytes": needed_bytes, "quota_gb": quota_gb},
    )]


def check_gpu(free_mib: Optional[int]) -> List[Finding]:
    return [Finding("no_gpu", BLOCKING, NO_GPU)] if free_mib is None else []


def check_vram(free_mib: Optional[int], needed_mib: int, task: str = TRAINING) -> List[Finding]:
    if free_mib is None:
        return check_gpu(free_mib)
    if free_mib >= needed_mib:
        return []
    return [Finding(
        "not_enough_vram", BLOCKING,
        f"{task} needs {needed_mib} MiB of free graphics memory and {free_mib} MiB are free. Close what uses the graphics card and try again.",
        detail={"free_mib": free_mib, "needed_mib": needed_mib},
    )]


def check_core(version: Optional[str], forced: bool) -> List[Finding]:
    availability = compat.training_availability(version, forced)
    if availability.available:
        return []
    return [Finding("core_not_validated", BLOCKING, availability.reason)]


def check_family(family: str, availability) -> List[Finding]:
    if not availability.available or family in availability.families:
        return []
    return [Finding(
        "core_not_validated", BLOCKING,
        f"Training this model family is off because it has not been validated on PotionUI {availability.core_version}. {compat.SWITCH_HINT}",
        detail={"family": family},
    )]
