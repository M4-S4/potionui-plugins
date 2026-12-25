from PIL import Image, ImageOps

DETECTION_SIDE = 640
SURE_SCORE = 0.6
FAINT_SCORE = 0.5
SCALED = {"x": 0, "y": 1, "width": 0, "height": 1}


def _reduced(path):
    with Image.open(path) as opened:
        image = ImageOps.exif_transpose(opened)
    if image.mode != "RGB":
        image = image.convert("RGBA")
    size = image.size
    image.thumbnail((DETECTION_SIDE, DETECTION_SIDE), Image.Resampling.LANCZOS)
    return image, (size[0] / image.width, size[1] / image.height)


def _enlarged(face, ratio):
    return {
        **face,
        **{name: face[name] * ratio[axis] for name, axis in SCALED.items()},
        "landmarks": [[x * ratio[0], y * ratio[1]] for x, y in face["landmarks"]],
    }


def _kept(faces, min_score):
    return [face for face in faces if face["score"] >= min_score] or faces[:1]


def find(images, min_score=SURE_SCORE, detect=None):
    if detect is None:
        from src.plugin_api import media

        detect = media.detect_faces
    reduced = [_reduced(path) for path in images]
    found = detect([image for image, _ in reduced], min_score=min(min_score, FAINT_SCORE))
    return [[_enlarged(face, ratio) for face in _kept(faces, min_score)] for faces, (_, ratio) in zip(found, reduced)]
