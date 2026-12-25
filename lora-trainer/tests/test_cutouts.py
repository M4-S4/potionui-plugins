import pytest
import torch
from backend import cutouts, gpu_guard, renders, runs
from PIL import Image

from .cutout_support import SUBJECT, cutter, model_entries, scene  # noqa: F401
from .weight_support import write_header_file


@pytest.fixture
def card(monkeypatch):
    from src.plugin_api import generation

    facts = {"cuda": True, "generating": False, "rendering": False, "training": [], "free": cutouts.FREE_MIB}
    monkeypatch.setattr(torch.cuda, "is_available", lambda: facts["cuda"])
    monkeypatch.setattr(torch.cuda, "empty_cache", lambda: None)
    monkeypatch.setattr(generation, "generation_active", lambda: facts["generating"])
    monkeypatch.setattr(renders, "busy", lambda: facts["rendering"])
    monkeypatch.setattr(runs, "in_states", lambda states: facts["training"])
    monkeypatch.setattr(gpu_guard, "free_mib", lambda: facts["free"])
    return facts


@pytest.mark.parametrize("prefix", ["", "module.", "_orig_mod.module."])
def test_the_background_removal_model_is_known_by_its_weights_whatever_its_name(cutter, prefix):  # noqa: F811
    write_header_file(cutter.folder / "a-face-detector.safetensors", {"other.weight": ("F32", [2, 2])})
    (cutter.folder / "b-broken.safetensors").write_bytes(b"broken")
    assert cutouts.model_file() is None

    (cutter.folder / "deeper").mkdir()
    wanted = write_header_file(cutter.folder / "deeper" / "anything.safetensors", model_entries(prefix))
    assert cutouts.model_file() == wanted


def test_the_subject_is_kept_whole_on_a_gray_square_with_the_share_of_the_image_it_fills(cutter, tmp_path):  # noqa: F811
    cutter.install()

    [found] = cutouts.of([scene(tmp_path / "a.png", box=(10, 20, 50, 40))])

    assert found.share == pytest.approx(0.08)
    with Image.open(found.path) as cut:
        assert cut.size == (40, 40)
        assert {cut.getpixel(point) for point in ((0, 0), (39, 9), (0, 30), (39, 39))} == {cutouts.GRAY}
        assert {cut.getpixel(point) for point in ((0, 10), (39, 10), (0, 29), (39, 29))} == {SUBJECT}


def test_an_image_without_a_subject_has_no_cut_out_and_a_share_of_zero(cutter, tmp_path):  # noqa: F811
    cutter.install()
    images = [scene(tmp_path / "empty.png"), scene(tmp_path / "full.png", box=(0, 0, 100, 100))]

    assert [found.path is None for found in cutouts.of(images)] == [True, False]
    assert cutouts.shares(images) == [0.0, pytest.approx(1.0)]


def test_large_images_are_reduced_and_turned_upright_before_the_subject_is_looked_for(cutter, tmp_path):  # noqa: F811
    cutter.install()
    turned = Image.Exif()
    turned[0x0112] = 6
    Image.new("RGB", (4096, 1024), SUBJECT).save(tmp_path / "photo.jpg", exif=turned)

    [found] = cutouts.of([tmp_path / "photo.jpg"])

    assert cutter.matting.sizes == [(256, 1024)]
    with Image.open(found.path) as cut:
        assert cut.size == (cutouts.KEPT_SIDE, cutouts.KEPT_SIDE)


def test_an_image_already_cut_out_is_not_computed_again_until_it_or_the_model_changes(cutter, tmp_path):  # noqa: F811
    cutter.install()
    image = scene(tmp_path / "a.png", box=(0, 0, 50, 50))
    first = cutouts.of([image, image])
    (tmp_path / "copy.png").write_bytes(image.read_bytes())

    assert cutouts.of([tmp_path / "copy.png"]) == first[:1]
    assert (len(cutter.matting.sizes), len(cutter.matting.loaded)) == (1, 1)

    first[0].path.unlink()
    assert cutouts.of([image]) == first[:1]
    scene(image, box=(0, 0, 10, 10))
    assert cutouts.shares([image]) == [pytest.approx(0.01)]
    cutter.install("a-newer-model.safetensors")
    cutouts.of([image])
    assert len(cutter.matting.sizes) == 4


def test_without_a_model_the_cut_out_says_so_and_loads_nothing(cutter, tmp_path):  # noqa: F811
    with pytest.raises(FileNotFoundError, match="background removal"):
        cutouts.of([scene(tmp_path / "a.png")])
    assert cutter.matting.loaded == []


@pytest.mark.parametrize("facts, device", [
    ({}, "cuda"), ({"cuda": False}, "cpu"), ({"generating": True}, "cpu"), ({"rendering": True}, "cpu"),
    ({"training": [{"id": "run"}]}, "cpu"), ({"free": cutouts.FREE_MIB - 1}, "cpu"), ({"free": None}, "cpu"),
])
def test_the_graphics_card_is_used_only_when_nothing_else_needs_it(cutter, card, tmp_path, facts, device):  # noqa: F811
    cutter.install()
    card.update(facts)

    cutouts.of([scene(tmp_path / "a.png", box=(0, 0, 50, 50))])

    assert cutter.matting.devices == [device]


def test_when_the_graphics_card_has_no_room_the_processor_finishes_the_images_left(cutter, card, tmp_path):  # noqa: F811
    cutter.install()
    cutter.matting.failures[2] = torch.cuda.OutOfMemoryError("no room")
    images = [scene(tmp_path / f"{side}.png", box=(0, 0, side, side)) for side in (10, 20, 50)]

    assert cutouts.shares(images) == [pytest.approx(share) for share in (0.01, 0.04, 0.25)]
    assert cutter.matting.devices == ["cuda", "cpu"]
    assert len(cutter.matting.sizes) == 4


def test_running_out_of_memory_on_the_processor_is_not_hidden(cutter, tmp_path):  # noqa: F811
    cutter.install()
    cutter.matting.failures[1] = torch.cuda.OutOfMemoryError("no room")

    with pytest.raises(torch.cuda.OutOfMemoryError):
        cutouts.of([scene(tmp_path / "a.png", box=(0, 0, 50, 50))])
