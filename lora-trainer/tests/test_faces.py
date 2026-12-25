import pytest
from backend import faces, identity
from backend.recipes import CHARACTER
from PIL import Image

EXIF_ORIENTATION = 0x0112
TURNED = 6
FACE = {"x": 10.0, "y": 20.0, "width": 30.0, "height": 40.0, "score": 0.9, "landmarks": [[12.0, 24.0], [30.0, 50.0]]}


@pytest.fixture
def detector(monkeypatch):
    from src.plugin_api import media

    calls = []

    def detect(images, min_score=0.5):
        calls.append((list(images), min_score))
        return [[dict(FACE)] for _image in images]

    monkeypatch.setattr(media, "detect_faces", detect)
    return calls


def saved(path, size, mode="RGB", **options):
    Image.new(mode, size).save(path, **options)
    return path


def test_a_large_photo_is_looked_at_reduced_and_its_faces_are_given_in_the_pixels_of_the_photo(tmp_path, detector):
    photo = saved(tmp_path / "large.png", (2560, 5120))

    ((face,),) = faces.find([photo], min_score=0.6)

    assert detector[0][0][0].size == (320, 640)
    assert face == {"x": 80, "y": 160, "width": 240, "height": 320, "score": 0.9, "landmarks": [[96, 192], [240, 400]]}


@pytest.mark.parametrize(
    "scores, kept",
    [((0.58, 0.52), [0.58]), ((0.9, 0.58), [0.9]), ((0.9, 0.6), [0.9, 0.6]), ((0.6,), [0.6]), ((0.49,), []), ((), [])],
)
def test_a_face_the_detector_is_less_sure_of_counts_only_when_it_is_the_best_one_of_an_image_without_a_sure_face(tmp_path, monkeypatch, scores, kept):
    from src.plugin_api import media

    def detect(images, min_score=0.5):
        return [[{**FACE, "score": score} for score in scores if score >= min_score] for _image in images]

    monkeypatch.setattr(media, "detect_faces", detect)
    (found,) = faces.find([saved(tmp_path / "reader.png", (8, 8))], min_score=0.6)

    assert [face["score"] for face in found] == kept


def test_an_image_already_small_keeps_its_size_and_its_boxes(tmp_path, detector):
    photo = saved(tmp_path / "small.png", (400, 300))

    assert faces.find([photo]) == [[FACE]]
    assert detector[0][0][0].size == (400, 300)


def test_a_photo_turned_by_its_exif_orientation_is_looked_at_as_it_is_displayed(tmp_path, detector):
    exif = Image.Exif()
    exif[EXIF_ORIENTATION] = TURNED
    photo = saved(tmp_path / "phone.jpg", (2560, 1280), exif=exif)

    ((face,),) = faces.find([photo])

    assert detector[0][0][0].size == (320, 640)
    assert (face["x"], face["y"]) == (40, 80)


def test_a_transparent_image_keeps_its_transparency_for_the_detector(tmp_path, detector):
    faces.find([saved(tmp_path / "cut-out.png", (1280, 1280), mode="LA")])

    image = detector[0][0][0]
    assert (image.mode, image.size) == ("RGBA", (640, 640))
    assert image.getpixel((0, 0))[3] == 0


def test_the_likeness_score_reads_the_face_found_on_the_reduced_image_at_its_place_in_the_photo(tmp_path, detector):
    photo = saved(tmp_path / "large.png", (1280, 1280))
    embedded = []

    vectors = identity.face_vectors(faces.find, lambda pairs: embedded.extend(pairs) or [[1.0] for _ in pairs])

    assert vectors([photo]) == [[1.0]]
    assert embedded == [(photo, [[24, 48], [60, 100]])]


def test_a_missing_detector_is_told_to_the_caller(tmp_path, monkeypatch):
    from src.plugin_api import media

    def detect(images, min_score=0.5):
        raise FileNotFoundError("no detector")

    monkeypatch.setattr(media, "detect_faces", detect)
    with pytest.raises(FileNotFoundError):
        faces.find([saved(tmp_path / "a.png", (8, 8))], min_score=CHARACTER.face_min_score)
