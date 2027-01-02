import dataclasses
import os
import shutil

import numpy as np
import pytest
from PIL import Image, ImageFilter

from backend import compat, image_checks, preflight
from backend.recipes import CHARACTER, CLOTHING, CREATURE, OBJECT, PLACE, POSE, STYLE
from engine.config import Buckets

SIDE = 512
BUCKETS = Buckets(area=256 * 256, step=64, upscale=False)
TRAINING_SIZE = "256x256"
TRIGGER = "kzeya"
VALIDATED = "0.4.0"
UNVALIDATED = "9.9.9"
ORIENTATION_TAG = 0x0112
CLOCKWISE_ORIENTATION = 6
MIB_NEEDED = 11000
BYTES_NEEDED = 3 * 10**9


def noise(size):
    return Image.frombytes("RGB", size, os.urandom(size[0] * size[1] * 3))


def checkerboard(side, cell):
    cells = (np.arange(side)[:, None] // cell + np.arange(side)[None, :] // cell) % 2
    return Image.fromarray((cells * 255).astype(np.uint8)).convert("RGB")


@pytest.fixture
def sharp_file(tmp_path):
    path = tmp_path / "sharp.png"
    noise((SIDE, SIDE)).save(path)
    return path


@pytest.fixture
def dataset(tmp_path, sharp_file):
    def build(count=CHARACTER.advised_images, captions=None):
        images = []
        for index in range(count):
            path = tmp_path / f"{index:04d}.png"
            shutil.copy(sharp_file, path)
            caption = captions.get(index, "a woman in a park") if captions else "a woman in a park"
            images.append(image_checks.ImageInput(item_id=f"item-{index}", path=path, caption=caption))
        return images

    return build


def replace(images, index, **changes):
    images[index] = dataclasses.replace(images[index], **changes)
    return images


def distinct_vectors(paths):
    return [[1.0 if column == row else 0.0 for column in range(len(paths))] for row in range(len(paths))]


def one_face_each(paths, min_score):
    return [[{"x": 0, "y": 0, "width": 10, "height": 10, "score": 0.9}] for _ in paths]


def all_large(paths):
    return [0.5] * len(paths)


def check(images, embed_images=distinct_vectors, detect_faces=one_face_each):
    return image_checks.check_images(images, CHARACTER, TRIGGER, BUCKETS, embed_images, detect_faces)


def codes(findings):
    return [finding.code for finding in findings]


def only(findings, code):
    found = [finding for finding in findings if finding.code == code]
    assert len(found) == 1, codes(findings)
    return found[0]


def test_a_clean_dataset_has_no_finding_and_can_be_launched(dataset):
    findings = check(dataset())

    assert findings == []
    assert preflight.summarize(findings).can_launch is True


def test_fewer_images_than_the_recipe_minimum_block_the_launch(dataset):
    finding = only(check(dataset(CHARACTER.min_images - 1)), "too_few_images")

    assert finding.severity == preflight.BLOCKING
    assert finding.item_id is None
    assert finding.detail == {"count": CHARACTER.min_images - 1, "minimum": CHARACTER.min_images}
    assert str(CHARACTER.min_images) in finding.message


def test_fewer_images_than_the_advice_level_give_a_warning_only(dataset):
    findings = check(dataset(CHARACTER.min_images))
    finding = only(findings, "few_images")

    assert finding.severity == preflight.WARNING
    assert finding.detail == {"count": CHARACTER.min_images, "advised": CHARACTER.advised_images}
    assert "too_few_images" not in codes(findings)
    assert preflight.summarize(findings).can_launch is True


@pytest.mark.parametrize("recipe", [STYLE, OBJECT])
def test_a_recipe_that_is_not_about_a_face_does_not_look_for_faces(dataset, recipe):
    asked = []

    def detect(paths, min_score):
        asked.append(paths)
        return [[] for _ in paths]

    findings = image_checks.check_images(dataset(), recipe, TRIGGER, BUCKETS, distinct_vectors, detect, subject_shares=all_large)

    assert asked == []
    assert not {"no_face", "face_model_missing"} & set(codes(findings))


@pytest.mark.parametrize("broken", ["missing", "not_an_image", "not_fetched"])
def test_an_unreadable_or_missing_image_blocks_the_launch(dataset, tmp_path, broken):
    images = dataset()
    if broken == "missing":
        images = replace(images, 3, path=tmp_path / "gone.png")
    elif broken == "not_an_image":
        images[3].path.write_bytes(b"not an image")
    else:
        images = replace(images, 3, path=None)

    finding = only(check(images), "unreadable_image")

    assert finding.severity == preflight.BLOCKING
    assert finding.item_id == "item-3"


@pytest.mark.parametrize("caption", ["", "   \n"])
def test_an_empty_caption_blocks_the_launch(dataset, caption):
    finding = only(check(dataset(captions={2: caption})), "empty_caption")

    assert finding.severity == preflight.BLOCKING
    assert finding.item_id == "item-2"


def test_an_image_too_small_for_any_bucket_blocks_the_launch(dataset):
    images = dataset()
    noise((BUCKETS.step - 1, SIDE)).save(images[4].path)

    finding = only(check(images), "image_too_small")

    assert finding.severity == preflight.BLOCKING
    assert finding.item_id == "item-4"
    assert finding.detail == {"width": BUCKETS.step - 1, "height": SIDE, "step": BUCKETS.step}


def test_one_unreadable_image_and_one_empty_caption_are_both_listed_and_block_the_launch(dataset):
    images = dataset(captions={5: ""})
    images[1].path.write_bytes(b"truncated")
    seen = []

    def embed(paths):
        seen.extend(paths)
        return distinct_vectors(paths)

    summary = preflight.summarize(check(images, embed_images=embed))

    assert summary.can_launch is False
    assert {(finding.code, finding.item_id) for finding in summary.findings if finding.severity == preflight.BLOCKING} == {
        ("unreadable_image", "item-1"),
        ("empty_caption", "item-5"),
    }
    assert images[1].path not in seen


def test_an_image_under_the_bucket_area_trains_at_a_lower_resolution_and_gives_a_warning(dataset):
    images = dataset()
    noise((SIDE, BUCKETS.step)).save(images[6].path)

    finding = only(check(images), "low_resolution")

    assert finding.severity == preflight.WARNING
    assert finding.item_id == "item-6"
    assert finding.detail == {"width": SIDE, "height": BUCKETS.step, "area": BUCKETS.area, "upscale": False}
    assert finding.message == (
        f"This image is {SIDE}x{BUCKETS.step} pixels, under the training size of {TRAINING_SIZE} pixels, "
        "so it trains at a lower resolution. Use a larger image if you have one, or turn on Upscale small images."
    )


def test_an_image_at_nine_tenths_of_the_training_area_or_more_is_not_low_resolution(dataset):
    images = dataset()
    noise((500, 450)).save(images[6].path)
    near = dataclasses.replace(BUCKETS, area=250000)

    findings = image_checks.check_images(images, CHARACTER, TRIGGER, near, distinct_vectors, one_face_each)

    assert "low_resolution" not in codes(findings)


def test_an_image_just_under_nine_tenths_of_the_training_area_is_low_resolution(dataset):
    images = dataset()
    noise((500, 449)).save(images[6].path)
    near = dataclasses.replace(BUCKETS, area=250000)

    findings = image_checks.check_images(images, CHARACTER, TRIGGER, near, distinct_vectors, one_face_each)

    assert only(findings, "low_resolution").item_id == "item-6"


def test_a_small_image_that_is_enlarged_says_so_instead_of_training_at_a_lower_resolution(dataset):
    images = dataset()
    noise((SIDE, BUCKETS.step)).save(images[6].path)
    enlarged = dataclasses.replace(BUCKETS, upscale=True)

    finding = only(image_checks.check_images(images, CHARACTER, TRIGGER, enlarged, distinct_vectors, one_face_each), "low_resolution")

    assert finding.severity == preflight.WARNING
    assert finding.message == (
        f"This image is {SIDE}x{BUCKETS.step} pixels and is enlarged to the training size of {TRAINING_SIZE} pixels, "
        "which adds no detail. Use a larger image if you have one."
    )
    assert finding.detail == {"width": SIDE, "height": BUCKETS.step, "area": BUCKETS.area, "upscale": True}


def test_image_sizes_are_read_with_their_exif_orientation_applied(dataset):
    images = dataset()
    exif = Image.Exif()
    exif[ORIENTATION_TAG] = CLOCKWISE_ORIENTATION
    path = images[6].path.with_suffix(".jpg")
    noise((SIDE, BUCKETS.step)).save(path, exif=exif)
    images = replace(images, 6, path=path)

    finding = only(check(images), "low_resolution")

    assert (finding.detail["width"], finding.detail["height"]) == (BUCKETS.step, SIDE)


def test_near_duplicate_images_give_one_warning_for_the_pair(dataset):
    images = dataset()

    def embed(paths):
        vectors = distinct_vectors(paths)
        vectors[7] = vectors[2]
        return vectors

    findings = check(images, embed_images=embed)
    finding = only(findings, "near_duplicates")

    assert finding.severity == preflight.WARNING
    assert finding.item_id == "item-7"
    assert finding.detail == {"duplicate_of": "item-2", "cosine": 1.0}
    assert preflight.summarize(findings).can_launch is True


def test_images_just_under_the_duplicate_threshold_are_not_reported(dataset):
    images = dataset()
    below = CHARACTER.duplicate_cosine - 0.01

    def embed(paths):
        vectors = distinct_vectors(paths)
        vectors[7] = [below if column == 2 else 0.0 for column in range(len(paths))]
        vectors[7][7] = (1 - below**2) ** 0.5
        return vectors

    assert "near_duplicates" not in codes(check(images, embed_images=embed))


def test_images_exactly_at_the_duplicate_threshold_are_reported(dataset):
    images = dataset()
    recipe = dataclasses.replace(CHARACTER, duplicate_cosine=1.0)

    def embed(paths):
        vectors = distinct_vectors(paths)
        vectors[7] = vectors[2]
        return vectors

    findings = image_checks.check_images(images, recipe, TRIGGER, BUCKETS, embed, one_face_each)

    assert only(findings, "near_duplicates").item_id == "item-7"


def test_an_image_exactly_at_the_training_area_is_not_low_resolution(dataset):
    images = dataset()
    exact = dataclasses.replace(BUCKETS, area=SIDE * SIDE)

    findings = image_checks.check_images(images, CHARACTER, TRIGGER, exact, distinct_vectors, one_face_each)

    assert "low_resolution" not in codes(findings)


def test_an_image_exactly_at_the_blur_threshold_is_not_blurry(dataset, sharp_file):
    images = dataset()
    with Image.open(sharp_file) as picture:
        recipe = dataclasses.replace(CHARACTER, blur_variance=image_checks.sharpness(picture))

    findings = image_checks.check_images(images, recipe, TRIGGER, BUCKETS, distinct_vectors, one_face_each)

    assert "blurry_image" not in codes(findings)


def test_an_image_without_a_detected_face_gives_a_warning(dataset):
    images = dataset()
    asked = []

    def detect(paths, min_score):
        asked.append(min_score)
        faces = one_face_each(paths, min_score)
        faces[8] = []
        return faces

    finding = only(check(images, detect_faces=detect), "no_face")

    assert finding.severity == preflight.WARNING
    assert finding.item_id == "item-8"
    assert asked == [CHARACTER.face_min_score]


@pytest.mark.parametrize(
    "caption, doubled",
    [("Kzeya smiling in a park", True), ("a portrait of kzeya, outdoors", True), ("kzeyas in a park", False)],
)
def test_a_caption_that_already_holds_the_trigger_word_gives_a_warning(dataset, caption, doubled):
    findings = check(dataset(captions={9: caption}))

    if doubled:
        finding = only(findings, "trigger_in_caption")
        assert finding.severity == preflight.WARNING
        assert finding.item_id == "item-9"
        assert finding.detail == {}
        assert TRIGGER in finding.message
    else:
        assert "trigger_in_caption" not in codes(findings)


def test_a_blurry_image_gives_a_warning(dataset):
    images = dataset()
    noise((SIDE, SIDE)).filter(ImageFilter.GaussianBlur(4)).save(images[10].path)

    finding = only(check(images), "blurry_image")

    assert finding.severity == preflight.WARNING
    assert finding.item_id == "item-10"
    assert finding.detail["threshold"] == CHARACTER.blur_variance
    assert finding.detail["sharpness"] < CHARACTER.blur_variance


def test_sharpness_does_not_depend_on_the_resolution_of_the_image():
    small = image_checks.sharpness(checkerboard(SIDE, 8))
    large = image_checks.sharpness(checkerboard(SIDE * 4, 32))

    assert small > CHARACTER.blur_variance
    assert large == pytest.approx(small, rel=0.05)


@pytest.mark.parametrize("model, code", [("embed_images", "image_embedder_missing"), ("detect_faces", "face_model_missing")])
def test_a_missing_model_skips_its_check_with_one_informative_warning(dataset, model, code):
    def missing(*args, **kwargs):
        raise FileNotFoundError("the weights are not on this server")

    findings = check(dataset(), **{model: missing})

    assert codes(findings) == [code]
    assert findings[0].severity == preflight.WARNING
    assert findings[0].item_id is None
    assert preflight.summarize(findings).can_launch is True


def test_base_weights_the_family_adapter_refuses_block_the_launch(tmp_path):
    def refuse(path):
        raise ValueError(f"{path.name} is not a MOSS-Image diffusion model")

    finding = only(preflight.check_weights(refuse, tmp_path / "dit.safetensors"), "weights_refused")

    assert finding.severity == preflight.BLOCKING
    assert "dit.safetensors is not a MOSS-Image diffusion model" in finding.message


def test_base_weights_the_family_adapter_accepts_pass(tmp_path):
    assert preflight.check_weights(lambda path: None, tmp_path / "dit.safetensors") == []


def test_free_disk_space_under_the_estimate_blocks_the_launch():
    finding = only(preflight.check_disk(BYTES_NEEDED - 1, BYTES_NEEDED), "not_enough_disk")

    assert finding.severity == preflight.BLOCKING
    assert finding.detail == {"free_bytes": BYTES_NEEDED - 1, "needed_bytes": BYTES_NEEDED}
    assert preflight.check_disk(BYTES_NEEDED, BYTES_NEEDED) == []


def test_free_graphics_memory_under_the_preset_need_blocks_the_launch():
    finding = only(preflight.check_vram(MIB_NEEDED - 1, MIB_NEEDED), "not_enough_vram")

    assert finding.severity == preflight.BLOCKING
    assert finding.detail == {"free_mib": MIB_NEEDED - 1, "needed_mib": MIB_NEEDED}
    assert preflight.check_vram(MIB_NEEDED, MIB_NEEDED) == []


def test_no_graphics_card_blocks_the_launch_with_its_own_code():
    finding = only(preflight.check_vram(None, MIB_NEEDED), "no_gpu")

    assert finding.severity == preflight.BLOCKING


@pytest.mark.parametrize("version, forced, blocked", [(VALIDATED, False, False), (UNVALIDATED, False, True), (None, False, True), (UNVALIDATED, True, False)])
def test_a_core_version_not_validated_blocks_the_launch_unless_an_administrator_forced_it(version, forced, blocked):
    findings = preflight.check_core(version, forced)

    assert codes(findings) == (["core_not_validated"] if blocked else [])
    if blocked:
        assert findings[0].severity == preflight.BLOCKING
        assert "administrator" in findings[0].message


def test_warnings_alone_do_not_block_the_launch():
    warning = preflight.Finding(code="few_images", severity=preflight.WARNING, message="m")
    blocking = preflight.Finding(code="no_gpu", severity=preflight.BLOCKING, message="m")

    assert preflight.summarize([warning]).can_launch is True
    assert preflight.summarize([warning, blocking]).can_launch is False


@pytest.mark.parametrize("families, blocked", [(("moss_image",), False), (("another_family",), True)])
def test_a_family_not_validated_on_this_core_blocks_the_launch(families, blocked):
    availability = compat.TrainingAvailability(True, "", VALIDATED, families)

    findings = preflight.check_family("moss_image", availability)

    assert codes(findings) == (["core_not_validated"] if blocked else [])
    if blocked:
        assert findings[0].severity == preflight.BLOCKING
        assert VALIDATED in findings[0].message


def test_a_core_already_refused_as_a_whole_gives_no_second_family_finding():
    availability = compat.training_availability(UNVALIDATED, False)

    assert preflight.check_family("moss_image", availability) == []


def test_a_run_that_would_take_the_plugin_over_its_disk_quota_blocks_the_launch():
    quota_gb = 2
    used = 10**9

    finding = only(preflight.check_quota(used, quota_gb * 10**9 - used + 1, quota_gb), "over_disk_quota")

    assert finding.severity == preflight.BLOCKING
    assert "2 GB" in finding.message and "1.0 GB" in finding.message
    assert finding.detail == {"used_bytes": used, "needed_bytes": quota_gb * 10**9 - used + 1, "quota_gb": quota_gb}
    assert preflight.check_quota(used, quota_gb * 10**9 - used, quota_gb) == []


def test_a_variant_that_holds_the_trigger_word_gives_its_own_warning_naming_the_variant(dataset):
    images = replace(dataset(), 3, variants=("sitting outdoors", "KZEYA on a bench"))

    finding = only(check(images), "trigger_in_caption")

    assert finding.severity == preflight.WARNING
    assert finding.item_id == "item-3"
    assert finding.detail == {"variant": 2}
    assert "Variant 2" in finding.message and TRIGGER in finding.message


def test_variants_without_the_trigger_word_add_no_finding(dataset):
    images = replace(dataset(), 3, variants=("sitting outdoors", "on a bench"))

    assert "trigger_in_caption" not in codes(check(images))


PORTRAIT = "standing by a window in a grey coat, soft morning light"
DISTINCT = (
    "standing by a window in a grey coat, soft morning light",
    "sitting on a wooden bench under tall trees, wearing jeans",
    "close-up portrait with a dark studio background and warm lamp",
    "walking along the beach at sunset, long shadows, summer dress",
    "leaning on a kitchen counter, holding a blue ceramic mug",
    "riding a bicycle through narrow streets, blurred shops behind",
    "reading a newspaper at an outdoor cafe, overcast afternoon sky",
    "full-body shot on a mountain trail, backpack and hiking boots",
    "laughing at a dinner table with candles, seen from the side",
    "looking over one shoulder in a crowded railway station hall",
)


def captioned(dataset, captions):
    return dataset(count=len(captions), captions=dict(enumerate(captions)))


def test_two_images_with_nearly_the_same_caption_give_one_warning_that_names_the_other_image(dataset):
    images = captioned(dataset, [*DISTINCT[:9], f"{PORTRAIT.upper()}!"])

    findings = check(images)
    finding = only(findings, "similar_captions")

    assert (finding.severity, finding.item_id) == (preflight.WARNING, "item-9")
    assert finding.detail == {"similar_to": "item-0", "similarity": 1.0}
    assert "captions_alike" not in codes(findings)
    assert preflight.summarize(findings).can_launch


def test_captions_that_each_describe_their_own_image_give_no_warning(dataset):
    found = codes(check(captioned(dataset, DISTINCT)))

    assert "similar_captions" not in found and "captions_alike" not in found


@pytest.mark.parametrize("shared, reported", [(8, True), (7, False)])
def test_captions_are_reported_from_eight_shared_words_out_of_ten(dataset, shared, reported):
    words = [f"word{number}" for number in range(10)]
    images = captioned(dataset, [" ".join(words), " ".join(words[:shared])])

    assert ("similar_captions" in codes(check(images))) is reported


@pytest.mark.parametrize("words, compared", [(5, False), (6, True)])
def test_a_caption_of_fewer_than_six_different_words_is_not_compared(dataset, words, compared):
    caption = " ".join(["word0", *(f"word{number}" for number in range(words))])

    assert ("similar_captions" in codes(check(captioned(dataset, [caption, caption])))) is compared


@pytest.mark.parametrize("shared, alike", [(6, True), (5, False)])
def test_a_dataset_whose_captions_mostly_repeat_each_other_gives_one_warning_for_the_whole_dataset(dataset, shared, alike):
    common = [f"common{number}" for number in range(shared)]
    captions = [" ".join([*common, *(f"own{image}x{number}" for number in range(3))]) for image in range(10)]

    findings = check(captioned(dataset, captions))

    assert "similar_captions" not in codes(findings)
    if alike:
        finding = only(findings, "captions_alike")
        assert (finding.severity, finding.item_id) == (preflight.WARNING, None)
        assert finding.detail == {"similarity": 0.5}
    else:
        assert "captions_alike" not in codes(findings)


def test_a_few_long_captions_among_short_ones_do_not_speak_for_the_whole_dataset(dataset):
    findings = check(captioned(dataset, [PORTRAIT, PORTRAIT, *["a portrait"] * 10]))

    assert "similar_captions" in codes(findings)
    assert "captions_alike" not in codes(findings)


def test_an_image_that_shows_several_faces_gives_a_warning_with_their_number(dataset):
    def crowd_on_the_third(paths, min_score):
        faces = one_face_each(paths, min_score)
        faces[2] = faces[2] * 3
        return faces

    findings = check(dataset(), detect_faces=crowd_on_the_third)
    finding = only(findings, "several_faces")

    assert (finding.severity, finding.item_id, finding.detail) == (preflight.WARNING, "item-2", {"count": 3})
    assert "3 faces" in finding.message
    assert "no_face" not in codes(findings)
    assert preflight.summarize(findings).can_launch


def people_findings(images, recipe, face_vectors, embed_images=distinct_vectors):
    findings = image_checks.check_images(
        images, recipe, TRIGGER, BUCKETS, embed_images, one_face_each, subject_shares=all_large, face_vectors=face_vectors,
    )
    return [finding for finding in findings if finding.code in {"same_person", "people_not_compared", "images_alike"}]


@pytest.mark.parametrize("recipe", [CLOTHING, POSE])
@pytest.mark.parametrize("same, found", [(6, []), (7, [("same_person", {"count": 7, "images": 12})])])
def test_one_person_on_more_than_half_of_the_images_gives_a_warning(dataset, recipe, same, found):
    findings = people_findings(dataset(12), recipe, lambda paths: [[1.0, *[0.0] * 12] if row < same else vector for row, vector in enumerate([0.0, *entry] for entry in distinct_vectors(paths))])

    assert [(finding.code, finding.detail) for finding in findings] == found
    assert all(finding.severity == preflight.WARNING for finding in findings)


def test_images_without_a_face_are_not_counted_as_one_person(dataset):
    assert people_findings(dataset(12), CLOTHING, lambda paths: [None] * len(paths)) == []


def test_missing_face_models_are_said_for_a_type_that_shows_people_only(dataset):
    def missing(paths):
        raise FileNotFoundError

    assert [codes(people_findings(dataset(12), recipe, missing)) for recipe in (CLOTHING, POSE, PLACE, OBJECT)] == [["people_not_compared"]] * 2 + [[]] * 2


@pytest.mark.parametrize("recipe, expected", [(POSE, ["images_alike"]), (CLOTHING, [])])
def test_images_that_look_alike_as_a_whole_give_one_warning_for_a_pose(dataset, recipe, expected):
    limit = POSE.alike_cosine
    close = [(limit + 0.02) ** 0.5, (1 - limit - 0.02) ** 0.5]

    def embed(paths):
        return [[close[0], *(close[1] * value for value in vector)] for vector in distinct_vectors(paths)]

    assert codes(people_findings(dataset(12), recipe, lambda paths: [None] * len(paths), embed)) == expected
    assert codes(people_findings(dataset(12), recipe, lambda paths: [None] * len(paths))) == []


def subject_findings(images, recipe, subject_shares):
    findings = image_checks.check_images(images, recipe, TRIGGER, BUCKETS, distinct_vectors, one_face_each, subject_shares=subject_shares)
    return [finding for finding in findings if finding.code in {"small_subject", "no_subject", "matting_model_missing"}]


@pytest.mark.parametrize("recipe", [OBJECT, CREATURE])
def test_an_image_where_the_subject_is_too_small_or_absent_gives_a_warning(dataset, recipe):
    limit = recipe.min_subject_share
    images = dataset(4)

    findings = subject_findings(images, recipe, lambda paths: [limit, limit / 2, 0.0, 1.0])

    assert [(finding.code, finding.item_id, finding.severity) for finding in findings] == [
        ("small_subject", "item-1", preflight.WARNING), ("no_subject", "item-2", preflight.WARNING),
    ]
    assert findings[0].detail == {"share": limit / 2, "threshold": limit}


def test_a_very_small_subject_is_never_said_to_fill_nothing(dataset):
    [finding] = subject_findings(dataset(1), CREATURE, lambda paths: [0.002])

    assert "about 1 %" in finding.message


@pytest.mark.parametrize("recipe", [CHARACTER, STYLE])
def test_the_size_of_the_subject_is_not_looked_at_for_a_person_or_a_style(dataset, recipe):
    assert subject_findings(dataset(2), recipe, lambda paths: pytest.fail("no subject may be cut out")) == []


def test_without_a_background_removal_model_one_warning_says_what_is_lost(dataset):
    def missing(paths):
        raise FileNotFoundError("no model")

    [finding] = subject_findings(dataset(3), CREATURE, missing)

    assert (finding.code, finding.severity, finding.item_id) == ("matting_model_missing", preflight.WARNING, None)
    assert "BiRefNet" in finding.message


def words_found(caption, code, recipe=CHARACTER, prose=True):
    image = image_checks.ImageInput(item_id="item-0", path=None, caption=caption)
    findings = image_checks.check_images(
        [image], recipe, TRIGGER, BUCKETS, distinct_vectors, one_face_each, prose, subject_shares=all_large, face_vectors=distinct_vectors,
    )
    return [finding.detail["words"] for finding in findings if finding.code == code]


@pytest.mark.parametrize("caption, words", [
    ("a photorealistic portrait in a park", ["photorealistic"]),
    ("a Photo-Realistic portrait in a park", ["photo-realistic"]),
    ("a hyper realistic portrait, 8K", ["hyper realistic", "8k"]),
    ("masterpiece, best quality, sitting on a bench", ["masterpiece", "best quality"]),
    ("sitting on a bench in high resolution", ["high resolution"]),
    ("an 8k photo, 8k, in a park", ["8k"]),
])
def test_a_caption_that_praises_the_image_names_each_word_once(caption, words):
    assert words_found(caption, "quality_words") == [words]


@pytest.mark.parametrize("caption", [
    "a realistic puppet on a shelf beside her",
    "standing at the door of room 48k",
    "holding masterpieces of the museum shop",
    "a blurred photo taken in the evening",
    "looking at the sharp edge of a cliff",
])
def test_a_caption_that_only_comes_close_to_a_quality_word_is_left_alone(caption):
    assert words_found(caption, "quality_words") == []


@pytest.mark.parametrize("caption, words", [
    ("smiling, with freckles on the cheeks", ["freckles"]),
    ("a freckled woman with a beauty mark", ["freckled", "beauty mark"]),
    ("a scar over the eyebrow, seen from the side", ["scar"]),
    ("a woman with a small, straight nose", ["straight nose"]),
    ("her nose is crooked, she sits in a car", ["nose is crooked"]),
    ("a woman with Blue Eyes in a cafe", ["blue eyes"]),
    ("a blue-eyed woman in a cafe", ["blue-eyed"]),
    ("her eyes are dark brown", ["eyes are dark brown"]),
    ("blue-green eyes, soft light", ["blue-green eyes"]),
    ("almond-shaped eyes and high cheekbones", ["almond-shaped eyes", "high cheekbones"]),
    ("pale skin and full lips, close-up", ["pale skin", "full lips"]),
])
def test_a_character_caption_that_describes_a_permanent_trait_names_it(caption, words):
    assert words_found(caption, "permanent_traits") == [words]


@pytest.mark.parametrize("caption", [
    "wearing a red scarf and a blue coat, eyes closed",
    "her eyes are half closed in the green light",
    "a red nose from the cold, snow falling",
    "a nose ring and red lipstick, close-up",
    "a tattoo on the left arm, sleeveless top",
    "looking at the camera with wide eyes",
    "in a blue dress, eyes on the book",
])
def test_a_caption_about_what_changes_from_one_image_to_the_next_is_left_alone(caption):
    assert words_found(caption, "permanent_traits") == []


@pytest.mark.parametrize("recipe", [STYLE, OBJECT, CREATURE, CLOTHING, PLACE, POSE])
def test_only_a_character_is_checked_for_permanent_traits_and_every_type_for_quality_words(recipe):
    caption = "a woman with freckles and blue eyes, 8k"

    assert words_found(caption, "permanent_traits", recipe) == []
    assert words_found(caption, "quality_words", recipe) == [["8k"]]


def test_captions_that_are_not_prose_are_not_checked_for_words():
    caption = "1girl, blue eyes, freckles, masterpiece"

    assert words_found(caption, "permanent_traits", prose=False) == []
    assert words_found(caption, "quality_words", prose=False) == []


def test_the_word_warnings_name_the_words_and_the_variant_and_let_the_run_start(dataset):
    images = replace(dataset(), 3, caption="a woman with freckles", variants=("on a bench", "on a bench, 8k, masterpiece"))

    findings = check(images)
    trait, quality = only(findings, "permanent_traits"), only(findings, "quality_words")

    assert (trait.severity, trait.item_id, trait.detail) == (preflight.WARNING, "item-3", {"words": ["freckles"]})
    assert (quality.severity, quality.item_id, quality.detail) == (preflight.WARNING, "item-3", {"words": ["8k", "masterpiece"], "variant": 2})
    assert trait.message.startswith("This caption") and "freckles" in trait.message
    assert quality.message.startswith("Variant 2 of this caption") and "8k, masterpiece" in quality.message
    assert preflight.summarize(findings).can_launch
