import dataclasses
import hashlib
import json

import pytest
import torch
from PIL import Image

from engine.config import Buckets, Dataset
from engine.data import CAPTIONS_FILE, Item, bucket_size, epoch_batches, face_weights, load_pixels, read_dataset
from engine.errors import EngineError

TINY = Buckets(area=128, step=2, upscale=False)
LARGE = Buckets(area=1048576, step=64, upscale=False)
LARGE_UPSCALE = Buckets(area=1048576, step=64, upscale=True)
RED = (255, 0, 0)
GREEN = (0, 255, 0)
BLUE = (0, 0, 255)
WHITE = (255, 255, 255)
ORIENTATION_TAG = 0x0112
CLOCKWISE_ORIENTATION = 6

BUCKET_TABLE = [
    ((2000, 2000), (1024, 1024)),
    ((3000, 2000), (1216, 832)),
    ((2000, 3000), (832, 1216)),
    ((3000, 1000), (1728, 576)),
    ((1000, 3000), (576, 1728)),
    ((2400, 1800), (1152, 832)),
    ((1024, 1024), (1024, 1024)),
]


def as_value(color):
    return torch.tensor([channel / 127.5 - 1.0 for channel in color])


def dataset_of(directory, trigger="zxq", class_word="woman"):
    return Dataset(version_dir=str(directory), trigger=trigger, class_word=class_word, caption_dropout=0.0, flip=False)


def write_captions(directory, document):
    (directory / CAPTIONS_FILE).write_text(json.dumps(document), encoding="utf-8")


def write_image(directory, name, size=(16, 16), color=RED):
    Image.new("RGB", size, color).save(directory / name)


def build(directory, entries, size=(16, 16)):
    for entry in entries:
        write_image(directory, entry["file"], size)
    write_captions(directory, {"schema": 1, "items": entries})
    return directory


def entries_of(*names):
    return [{"file": name, "caption": f"caption of {name}"} for name in names]


def expect_data_error(directory, buckets, culprit):
    with pytest.raises(EngineError) as raised:
        read_dataset(dataset_of(directory), buckets)
    assert raised.value.error_class == "data"
    assert culprit in raised.value.message
    assert raised.value.detail["file"] == culprit


def halves(directory, name, size=(32, 16), orientation=None):
    image = Image.new("RGB", size, RED)
    image.paste(Image.new("RGB", (size[0] // 2, size[1]), BLUE), (size[0] // 2, 0))
    exif = Image.Exif()
    if orientation is not None:
        exif[ORIENTATION_TAG] = orientation
    image.save(directory / name, exif=exif)
    write_captions(directory, {"schema": 1, "items": entries_of(name)})
    return read_dataset(dataset_of(directory), TINY)[0]


def fake_item(index, bucket):
    return Item(index=index, file=f"{index}.png", path=None, caption="c", width=1, height=1, bucket=bucket, sha256="0")


def seeded(seed):
    return torch.Generator().manual_seed(seed)


def test_items_follow_the_order_of_the_captions_file(tmp_path):
    build(tmp_path, entries_of("b.png", "a.png", "c.png"))
    items = read_dataset(dataset_of(tmp_path), TINY)
    assert [item.file for item in items] == ["b.png", "a.png", "c.png"]
    assert [item.index for item in items] == [0, 1, 2]
    assert all(item.path == tmp_path / item.file for item in items)


def test_an_item_records_its_pixel_size_bucket_and_file_digest(tmp_path):
    build(tmp_path, entries_of("a.png"), size=(20, 10))
    (item,) = read_dataset(dataset_of(tmp_path), TINY)
    assert (item.width, item.height) == (20, 10)
    assert item.bucket == (16, 8)
    assert item.sha256 == hashlib.sha256((tmp_path / "a.png").read_bytes()).hexdigest()
    with pytest.raises(dataclasses.FrozenInstanceError):
        item.width = 1


def test_the_trigger_and_the_class_word_lead_the_caption_and_the_text_is_stripped(tmp_path):
    build(tmp_path, [{"file": "a.png", "caption": "  standing in a field \n"}])
    (item,) = read_dataset(dataset_of(tmp_path, "zxq", "woman"), TINY)
    assert item.caption == "zxq woman, standing in a field"


def test_the_size_of_an_item_is_the_size_after_the_exif_orientation(tmp_path):
    item = halves(tmp_path, "a.jpg", orientation=CLOCKWISE_ORIENTATION)
    assert (item.width, item.height) == (16, 32)
    assert item.bucket == (8, 16)


def test_a_missing_directory_is_a_data_error_naming_it(tmp_path):
    expect_data_error(tmp_path / "gone", TINY, "gone")


def test_a_missing_captions_file_is_a_data_error_naming_it(tmp_path):
    expect_data_error(tmp_path, TINY, CAPTIONS_FILE)


@pytest.mark.parametrize("text", ["{not json", "", "[]", "3", "null"])
def test_a_captions_file_that_is_not_a_json_object_is_a_data_error_naming_it(tmp_path, text):
    (tmp_path / CAPTIONS_FILE).write_text(text, encoding="utf-8")
    expect_data_error(tmp_path, TINY, CAPTIONS_FILE)


@pytest.mark.parametrize(
    "document",
    [
        {"items": []},
        {"schema": 1},
        {"schema": 2, "items": entries_of("a.png")},
        {"schema": "1", "items": entries_of("a.png")},
        {"schema": True, "items": entries_of("a.png")},
        {"schema": 1, "items": []},
        {"schema": 1, "items": "a.png"},
        {"schema": 1, "items": ["a.png"]},
        {"schema": 1, "items": [{"file": "a.png"}]},
        {"schema": 1, "items": [{"caption": "x"}]},
        {"schema": 1, "items": [{"file": 3, "caption": "x"}]},
    ],
)
def test_a_captions_file_of_the_wrong_shape_is_a_data_error_naming_it(tmp_path, document):
    write_image(tmp_path, "a.png")
    write_captions(tmp_path, document)
    expect_data_error(tmp_path, TINY, CAPTIONS_FILE)


@pytest.mark.parametrize("name", ["sub/a.png", "../a.png", "/a.png", "..", ".", "", "sub\\a.png", "C:a.png", "C:\\a.png"])
def test_a_file_entry_that_is_not_a_plain_file_name_is_a_data_error(tmp_path, name):
    write_captions(tmp_path, {"schema": 1, "items": [{"file": name, "caption": "x"}]})
    expect_data_error(tmp_path, TINY, name)


@pytest.mark.parametrize("name", ["sub/a.png", "../a.png"])
def test_an_image_that_exists_outside_the_version_directory_is_still_refused(tmp_path, name):
    version = tmp_path / "version"
    (version / "sub").mkdir(parents=True)
    Image.new("RGB", (16, 16), RED).save(version / name)
    write_captions(version, {"schema": 1, "items": [{"file": name, "caption": "x"}]})
    with pytest.raises(EngineError) as raised:
        read_dataset(dataset_of(version), TINY)
    assert raised.value.error_class == "data"
    assert "plain file name" in raised.value.message


def test_the_same_file_listed_twice_is_a_data_error_naming_it(tmp_path):
    build(tmp_path, entries_of("a.png", "b.png"))
    write_captions(tmp_path, {"schema": 1, "items": entries_of("a.png", "b.png", "a.png")})
    expect_data_error(tmp_path, TINY, "a.png")


def test_a_missing_image_is_a_data_error_naming_it(tmp_path):
    build(tmp_path, entries_of("a.png"))
    write_captions(tmp_path, {"schema": 1, "items": entries_of("a.png", "gone.png")})
    expect_data_error(tmp_path, TINY, "gone.png")


def test_a_directory_in_place_of_an_image_is_a_data_error_naming_it(tmp_path):
    (tmp_path / "a.png").mkdir()
    write_captions(tmp_path, {"schema": 1, "items": entries_of("a.png")})
    expect_data_error(tmp_path, TINY, "a.png")


def test_a_file_that_is_not_an_image_is_a_data_error_naming_it(tmp_path):
    (tmp_path / "a.png").write_bytes(b"this is text")
    write_captions(tmp_path, {"schema": 1, "items": entries_of("a.png")})
    expect_data_error(tmp_path, TINY, "a.png")


def test_a_truncated_image_is_a_data_error_naming_it(tmp_path):
    big = Image.effect_noise((64, 64), 80).convert("RGB")
    big.save(tmp_path / "a.png")
    data = (tmp_path / "a.png").read_bytes()
    (tmp_path / "a.png").write_bytes(data[: len(data) // 2])
    write_captions(tmp_path, {"schema": 1, "items": entries_of("a.png")})
    expect_data_error(tmp_path, TINY, "a.png")


def test_an_image_that_PIL_refuses_as_a_decompression_bomb_is_a_data_error_naming_it(tmp_path, monkeypatch):
    build(tmp_path, entries_of("a.png"))
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 10)
    expect_data_error(tmp_path, TINY, "a.png")


@pytest.mark.parametrize("caption", [None, 3, ["x"], "", "   \n\t"])
def test_a_caption_that_is_not_text_or_is_blank_is_a_data_error_naming_the_file(tmp_path, caption):
    write_image(tmp_path, "a.png")
    write_captions(tmp_path, {"schema": 1, "items": [{"file": "a.png", "caption": caption}]})
    expect_data_error(tmp_path, TINY, "a.png")


def test_an_image_too_small_to_fill_the_smallest_bucket_is_a_data_error_naming_it(tmp_path):
    build(tmp_path, entries_of("a.png"))
    write_image(tmp_path, "thin.png", size=(1, 16))
    write_captions(tmp_path, {"schema": 1, "items": entries_of("a.png", "thin.png")})
    expect_data_error(tmp_path, TINY, "thin.png")


@pytest.mark.parametrize(("size", "expected"), BUCKET_TABLE)
def test_bucket_sizes_for_common_aspect_ratios_are_the_largest_step_multiples_within_the_area(size, expected):
    assert bucket_size(*size, LARGE) == expected


@pytest.mark.parametrize(("size", "expected"), BUCKET_TABLE)
def test_a_bucket_never_exceeds_the_target_area_and_its_sides_are_step_multiples(size, expected):
    width, height = bucket_size(*size, LARGE)
    assert width * height <= LARGE.area
    assert width % LARGE.step == 0
    assert height % LARGE.step == 0


def test_a_small_image_is_not_enlarged_without_upscale():
    assert bucket_size(512, 512, LARGE) == (512, 512)
    assert bucket_size(300, 200, LARGE) == (256, 192)


def test_a_small_image_is_enlarged_to_the_target_area_with_upscale():
    assert bucket_size(512, 512, LARGE_UPSCALE) == (1024, 1024)
    assert bucket_size(300, 200, LARGE_UPSCALE) == (1216, 832)


@pytest.mark.parametrize(("size", "expected"), [
    ((1600, 900), (1344, 768)),
    ((1920, 1080), (1344, 768)),
    ((900, 1600), (768, 1344)),
    ((4096, 1024), (2048, 512)),
    ((3072, 3072), (1024, 1024)),
    ((1200, 1200), (1024, 1024)),
    ((2400, 600), (2048, 512)),
    ((520, 2080), (512, 2048)),
    ((748, 2992), (512, 2048)),
])
def test_a_side_that_lands_exactly_on_a_step_multiple_keeps_that_multiple(size, expected):
    assert bucket_size(*size, LARGE) == expected


def test_a_side_below_the_step_is_refused_by_bucket_size():
    with pytest.raises(ValueError):
        bucket_size(63, 500, LARGE)


def test_pixels_are_a_float32_tensor_in_the_range_minus_one_to_one(tmp_path):
    item = halves(tmp_path, "a.png")
    pixels = load_pixels(item)
    assert pixels.dtype == torch.float32
    assert pixels.shape == (3, item.bucket[1], item.bucket[0])
    assert pixels.min() >= -1.0
    assert pixels.max() <= 1.0


def test_pure_channel_values_map_to_the_ends_of_the_range(tmp_path):
    item = halves(tmp_path, "a.png")
    pixels = load_pixels(item)
    assert torch.allclose(pixels[:, 4, 0], as_value(RED), atol=0.02)
    assert torch.allclose(pixels[:, 4, -1], as_value(BLUE), atol=0.02)
    assert torch.allclose(as_value(WHITE), torch.ones(3), atol=1e-6)
    assert torch.allclose(as_value((0, 0, 0)), -torch.ones(3), atol=1e-6)


def test_a_flip_mirrors_the_image_left_to_right(tmp_path):
    item = halves(tmp_path, "a.png")
    plain = load_pixels(item)
    flipped = load_pixels(item, flip=True)
    assert torch.allclose(flipped, plain.flip(-1), atol=0.02)
    assert torch.allclose(flipped[:, 4, 0], as_value(BLUE), atol=0.02)
    assert torch.allclose(flipped[:, 4, -1], as_value(RED), atol=0.02)


def test_the_flip_is_off_by_default(tmp_path):
    item = halves(tmp_path, "a.png")
    assert torch.equal(load_pixels(item), load_pixels(item, flip=False))


def test_an_image_wider_than_its_bucket_is_cropped_at_the_centre(tmp_path):
    image = Image.new("RGB", (48, 4), RED)
    image.paste(Image.new("RGB", (16, 4), GREEN), (16, 0))
    image.paste(Image.new("RGB", (16, 4), BLUE), (32, 0))
    image.save(tmp_path / "a.png")
    item = Item(index=0, file="a.png", path=tmp_path / "a.png", caption="c", width=48, height=4, bucket=(2, 2), sha256="0")
    pixels = load_pixels(item)
    assert pixels.shape == (3, 2, 2)
    assert torch.allclose(pixels, as_value(GREEN).reshape(3, 1, 1).expand(3, 2, 2), atol=0.02)


def test_an_image_taller_than_its_bucket_is_cropped_at_the_centre(tmp_path):
    image = Image.new("RGB", (4, 48), RED)
    image.paste(Image.new("RGB", (4, 16), GREEN), (0, 16))
    image.paste(Image.new("RGB", (4, 16), BLUE), (0, 32))
    image.save(tmp_path / "a.png")
    item = Item(index=0, file="a.png", path=tmp_path / "a.png", caption="c", width=4, height=48, bucket=(2, 2), sha256="0")
    pixels = load_pixels(item)
    assert torch.allclose(pixels, as_value(GREEN).reshape(3, 1, 1).expand(3, 2, 2), atol=0.02)


def test_an_image_larger_than_its_upscaled_bucket_is_enlarged_to_cover_it(tmp_path):
    Image.new("RGB", (4, 4), BLUE).save(tmp_path / "a.png")
    item = Item(index=0, file="a.png", path=tmp_path / "a.png", caption="c", width=4, height=4, bucket=(8, 6), sha256="0")
    pixels = load_pixels(item)
    assert pixels.shape == (3, 6, 8)
    assert torch.allclose(pixels, as_value(BLUE).reshape(3, 1, 1).expand(3, 6, 8), atol=0.02)


def test_the_exif_orientation_is_applied_before_the_resize(tmp_path):
    item = halves(tmp_path, "a.png", orientation=CLOCKWISE_ORIENTATION)
    pixels = load_pixels(item)
    assert pixels.shape == (3, 16, 8)
    assert torch.allclose(pixels[:, 1, 4], as_value(RED), atol=0.02)
    assert torch.allclose(pixels[:, 14, 4], as_value(BLUE), atol=0.02)


def test_transparent_pixels_become_white(tmp_path):
    Image.new("RGBA", (16, 16), (255, 0, 0, 0)).save(tmp_path / "a.png")
    write_captions(tmp_path, {"schema": 1, "items": entries_of("a.png")})
    (item,) = read_dataset(dataset_of(tmp_path), TINY)
    assert torch.allclose(load_pixels(item), torch.ones(3, *reversed(item.bucket)), atol=0.02)


def test_half_transparent_black_becomes_mid_grey(tmp_path):
    Image.new("RGBA", (16, 16), (0, 0, 0, 128)).save(tmp_path / "a.png")
    write_captions(tmp_path, {"schema": 1, "items": entries_of("a.png")})
    (item,) = read_dataset(dataset_of(tmp_path), TINY)
    assert torch.allclose(load_pixels(item), torch.zeros(3, *reversed(item.bucket)), atol=0.02)


def test_a_palette_image_with_transparency_is_flattened_over_white(tmp_path):
    image = Image.new("P", (16, 16), 0)
    image.putpalette([255, 0, 0] + [0, 0, 0] * 255)
    image.save(tmp_path / "a.png", transparency=0)
    write_captions(tmp_path, {"schema": 1, "items": entries_of("a.png")})
    (item,) = read_dataset(dataset_of(tmp_path), TINY)
    assert torch.allclose(load_pixels(item), torch.ones(3, *reversed(item.bucket)), atol=0.02)


def test_a_grayscale_image_is_returned_with_three_equal_channels(tmp_path):
    Image.new("L", (16, 16), 255).save(tmp_path / "a.png")
    write_captions(tmp_path, {"schema": 1, "items": entries_of("a.png")})
    (item,) = read_dataset(dataset_of(tmp_path), TINY)
    pixels = load_pixels(item)
    assert pixels.shape[0] == 3
    assert torch.allclose(pixels, torch.ones_like(pixels), atol=0.02)


def mixed_items():
    buckets = [(8, 8)] * 7 + [(16, 8)] * 5 + [(8, 16)] * 1
    return tuple(fake_item(position, bucket) for position, bucket in enumerate(buckets))


def test_the_batches_of_the_buckets_are_interleaved_and_not_served_one_bucket_after_the_other():
    items = tuple(fake_item(position, bucket) for position, bucket in enumerate([(8, 8)] * 8 + [(16, 8)] * 8))
    served = [items[batch[0]].bucket for batch in epoch_batches(items, 1, torch.Generator().manual_seed(3))]
    assert served != sorted(served)
    assert served != sorted(served, reverse=True)


def test_an_image_larger_than_its_bucket_is_averaged_down_and_not_sampled_one_pixel_in_two(tmp_path):
    board = Image.new("RGB", (32, 32), WHITE)
    for x in range(32):
        for y in range(32):
            if (x + y) % 2:
                board.putpixel((x, y), (0, 0, 0))
    board.save(tmp_path / "a.png")
    write_captions(tmp_path, {"schema": 1, "items": entries_of("a.png")})
    (item,) = read_dataset(dataset_of(tmp_path), Buckets(area=256, step=16, upscale=False))
    pixels = load_pixels(item)
    assert pixels.shape == (3, 16, 16)
    assert pixels.abs().max() < 0.5


def test_a_batch_never_mixes_two_buckets():
    items = mixed_items()
    for batch in epoch_batches(items, 3, seeded(1)):
        assert len({items[position].bucket for position in batch}) == 1


def test_every_item_appears_exactly_once_per_epoch():
    items = mixed_items()
    flat = sorted(position for batch in epoch_batches(items, 3, seeded(1)) for position in batch)
    assert flat == list(range(len(items)))


def test_the_short_last_batch_of_a_group_is_kept():
    items = mixed_items()
    sizes = sorted(len(batch) for batch in epoch_batches(items, 3, seeded(1)))
    assert sizes == [1, 1, 2, 3, 3, 3]


def test_a_batch_size_larger_than_every_group_gives_one_batch_per_bucket():
    batches = epoch_batches(mixed_items(), 100, seeded(1))
    assert sorted(len(batch) for batch in batches) == [1, 5, 7]


def test_batches_are_tuples_of_tuples():
    batches = epoch_batches(mixed_items(), 3, seeded(1))
    assert isinstance(batches, tuple)
    assert all(isinstance(batch, tuple) for batch in batches)


def test_equal_generator_states_give_identical_batches():
    items = mixed_items()
    assert epoch_batches(items, 3, seeded(7)) == epoch_batches(items, 3, seeded(7))


def test_different_seeds_give_different_batches():
    items = mixed_items()
    assert epoch_batches(items, 3, seeded(7)) != epoch_batches(items, 3, seeded(8))


def test_the_generator_advances_so_consecutive_epochs_differ():
    items = mixed_items()
    generator = seeded(7)
    assert epoch_batches(items, 3, generator) != epoch_batches(items, 3, generator)


def test_a_single_bucket_dataset_is_cut_into_equal_batches_and_a_remainder():
    items = tuple(fake_item(position, (8, 8)) for position in range(7))
    batches = epoch_batches(items, 2, seeded(1))
    assert sorted(len(batch) for batch in batches) == [1, 2, 2, 2]


def test_variants_get_the_trigger_and_class_word_and_keep_their_order_after_the_main_caption(tmp_path):
    build(tmp_path, [{"file": "a.png", "caption": "standing", "variants": [" sitting ", "walking"]}])
    (item,) = read_dataset(dataset_of(tmp_path), TINY)
    assert item.caption == "zxq woman, standing"
    assert item.variants == ("zxq woman, sitting", "zxq woman, walking")


def test_an_item_without_variants_has_none(tmp_path):
    build(tmp_path, entries_of("a.png"))
    (item,) = read_dataset(dataset_of(tmp_path), TINY)
    assert item.variants == ()


@pytest.mark.parametrize("variants", ["sitting", [""], ["  "], [3], [None], {"a": "b"}])
def test_variants_that_are_not_a_list_of_texts_are_a_data_error_naming_the_file(tmp_path, variants):
    write_image(tmp_path, "a.png")
    write_captions(tmp_path, {"schema": 1, "items": [{"file": "a.png", "caption": "x", "variants": variants}]})
    expect_data_error(tmp_path, TINY, "a.png")


def test_a_face_box_in_the_captions_file_is_kept_on_its_item_and_an_entry_without_one_has_none(tmp_path):
    entries = entries_of("a.png", "b.png")
    entries[0]["face"] = [0.25, 0.5, 0.75, 1]
    items = read_dataset(dataset_of(build(tmp_path, entries)), TINY)
    assert items[0].face == (0.25, 0.5, 0.75, 1.0)
    assert items[1].face is None


@pytest.mark.parametrize(
    "face",
    [[0.1, 0.1, 0.5], [0.1, 0.1, 0.5, 1.5], [0.5, 0.1, 0.5, 0.9], [0.1, 0.9, 0.5, 0.2], [0.1, 0.1, True, 0.5], "box", [0.1, 0.1, "0.5", 0.9]],
)
def test_a_broken_face_box_is_a_data_error_naming_the_image(tmp_path, face):
    entries = entries_of("a.png")
    entries[0]["face"] = face
    expect_data_error(build(tmp_path, entries), TINY, "a.png")


def face_item(face, width=48, height=32, bucket=(16, 16)):
    return Item(index=0, file="a.png", path=None, caption="c", width=width, height=height, bucket=bucket, sha256="0", face=face)


INSIDE = [[0.25] * 4, [0.25, 0.25, 1, 1], [0.25, 0.25, 1, 1], [0.25] * 4]


def test_the_face_weights_follow_the_centre_crop_and_give_full_weight_to_the_cells_the_box_touches():
    weights = face_weights(face_item((0.5, 0.25, 20 / 24, 0.75)), False, (4, 4), 0.25)
    assert weights.tolist() == INSIDE


def test_the_face_weights_of_a_mirrored_image_are_mirrored():
    weights = face_weights(face_item((0.5, 0.25, 20 / 24, 0.75)), True, (4, 4), 0.25)
    assert weights.tolist() == [row[::-1] for row in INSIDE]


def test_a_face_box_cut_by_the_crop_keeps_only_its_visible_part():
    weights = face_weights(face_item((0.0, 0.0, 0.1, 0.5)), False, (4, 4), 0.0)
    assert weights.tolist() == [[0.0] * 4] * 4
    weights = face_weights(face_item((0.0, 0.0, 0.25, 0.5)), False, (4, 4), 0.0)
    assert weights.tolist() == [[1.0, 0.0, 0.0, 0.0], [1.0, 0.0, 0.0, 0.0], [0.0] * 4, [0.0] * 4]


def test_the_weight_inside_the_face_box_can_be_lower_than_outside():
    weights = face_weights(face_item((0.0, 0.0, 0.25, 0.5)), False, (4, 4), 1.0, 0.1)
    assert sorted(set(weights.flatten().tolist())) == [pytest.approx(0.1), 1.0]
    assert torch.equal(weights == 1.0, face_weights(face_item((0.0, 0.0, 0.25, 0.5)), False, (4, 4), 0.0) == 0.0)


def test_an_item_without_a_face_box_has_no_face_weights():
    assert face_weights(face_item(None), False, (4, 4), 0.25) is None


def test_every_extra_area_adds_one_more_item_per_image_with_its_own_bucket_after_the_main_ones(tmp_path):
    directory = build(tmp_path, entries_of("a.png", "b.png"), size=(32, 32))
    buckets = Buckets(area=1024, step=2, upscale=False, extra_areas=(256, 64))
    items = read_dataset(dataset_of(directory), buckets)
    assert [(item.file, item.bucket) for item in items] == [
        ("a.png", (32, 32)), ("b.png", (32, 32)), ("a.png", (16, 16)), ("b.png", (16, 16)), ("a.png", (8, 8)), ("b.png", (8, 8)),
    ]
    assert items[2] == dataclasses.replace(items[0], bucket=(16, 16))


def test_an_extra_area_that_gives_an_image_its_main_bucket_again_adds_no_copy_of_it(tmp_path):
    directory = build(tmp_path, entries_of("a.png"), size=(32, 32))
    items = read_dataset(dataset_of(directory), Buckets(area=1024, step=2, upscale=False, extra_areas=(1000, 256)))
    assert [item.bucket for item in items] == [(32, 32), (30, 30), (16, 16)]
    items = read_dataset(dataset_of(directory), Buckets(area=1024, step=16, upscale=False, extra_areas=(1100,)))
    assert [item.bucket for item in items] == [(32, 32)]
