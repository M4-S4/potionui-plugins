import importlib.util
import json
import sys
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
import torch
from PIL import Image

from src.platform.util import face_identity
from test_lora_trainer_support import PLUGIN_ROOT, forget_plugin_modules

POINTS = [38.0, 52.0, 74.0, 52.0, 56.0, 72.0, 42.0, 92.0, 71.0, 92.0]
RAW_VECTOR = [3.0, 4.0]
UNIT_VECTOR = [0.6, 0.8]
WIDE, NARROW = (128, 128), (64, 48)


@pytest.fixture
def identity_score():
    spec = importlib.util.spec_from_file_location("lora_trainer_identity_score", PLUGIN_ROOT / "tests" / "manual" / "identity_score.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def backend_path():
    path = list(sys.path)
    forget_plugin_modules()
    sys.path.insert(0, str(PLUGIN_ROOT))
    try:
        yield
    finally:
        forget_plugin_modules()
        sys.path[:] = path


class Detector:
    def setInputSize(self, size):
        return None

    def detect(self, picture):
        return 1, [[10.0, 10.0, 80.0, 90.0, *POINTS, 0.9]] if picture.shape[1] == WIDE[0] else None


class Session:
    def __init__(self):
        self.shapes = []

    def get_inputs(self):
        return [SimpleNamespace(name="data")]

    def run(self, outputs, feeds):
        self.shapes.append(feeds["data"].shape)
        return [np.asarray([RAW_VECTOR], dtype=np.float32)]


def test_the_vectors_tool_given_both_model_files_runs_the_face_functions_of_the_core_outside_the_server(tmp_path, monkeypatch, capsys, identity_score):
    images = tmp_path / "images"
    images.mkdir()
    Image.new("RGB", WIDE, (120, 90, 60)).save(images / "face.png")
    Image.new("RGB", NARROW, (10, 20, 30)).save(images / "none.png")
    detector, embedder = tmp_path / "detector.onnx", tmp_path / "embedder.onnx"
    detector.write_bytes(b"d")
    embedder.write_bytes(b"e")
    created, opened, session = [], [], Session()
    monkeypatch.setattr(cv2.FaceDetectorYN, "create", lambda *arguments: created.append(arguments[0]) or Detector())
    monkeypatch.setattr(face_identity, "new_session", lambda path: opened.append(path) or session)
    out = tmp_path / "vectors.json"

    code = identity_score.main(["vectors", "--images", str(images), "--out", str(out), "--detector", str(detector), "--embedder", str(embedder)])

    assert code == 0
    face, none = json.loads(out.read_text())["images"]
    assert face["file"] == "face.png" and face["vector"] == pytest.approx(UNIT_VECTOR) and face["faces"] == 1
    assert none == {"file": "none.png", "vector": None, "faces": 0}
    assert created == [str(detector)] and opened == [str(embedder)]
    assert session.shapes == [(1, 3, face_identity.SIZE, face_identity.SIZE)]
    assert json.loads(capsys.readouterr().out)["faces"] == 1


SIDE = 32
VISION_FOLDER = "vision_embeddings/google-siglip-base-patch16-224"


def tiny_vision_model(root):
    from transformers import SiglipConfig, SiglipImageProcessor, SiglipModel

    small = {"hidden_size": 16, "intermediate_size": 16, "num_hidden_layers": 1, "num_attention_heads": 2}
    folder = root / VISION_FOLDER
    folder.mkdir(parents=True)
    torch.manual_seed(1)
    SiglipModel(SiglipConfig(text_config={**small, "vocab_size": 32, "bos_token_id": 0, "eos_token_id": 1}, vision_config={**small, "image_size": SIDE, "patch_size": 16})).save_pretrained(folder)
    SiglipImageProcessor(size={"height": SIDE, "width": SIDE}).save_pretrained(folder)


def test_the_pictures_tool_gives_the_vectors_of_the_vision_model_of_the_core_outside_the_server(tmp_path, monkeypatch, capsys, identity_score):
    from transformers import AutoProcessor, SiglipImageProcessor

    images = tmp_path / "images"
    images.mkdir()
    for index in range(identity_score.PICTURES_AT_ONCE + 1):
        Image.effect_noise((40 + index, 40), 20 * (index + 1)).convert("RGB").save(images / f"{index:02d}.png")
    (images / "10.png").write_bytes((images / "00.png").read_bytes())
    tiny_vision_model(tmp_path / "models")
    monkeypatch.setattr(AutoProcessor, "from_pretrained", SiglipImageProcessor.from_pretrained)
    out = tmp_path / "pictures.json"

    code = identity_score.main(["pictures", "--images", str(images), "--models", str(tmp_path / "models"), "--out", str(out)])

    assert code == 0, capsys.readouterr().err
    found = json.loads(out.read_text())["images"]
    assert [entry["file"] for entry in found] == sorted(path.name for path in images.iterdir())
    vectors = np.asarray([entry["vector"] for entry in found])
    assert np.linalg.norm(vectors, axis=1) == pytest.approx(np.ones(len(found)), abs=1e-5)
    assert vectors[0] == pytest.approx(vectors[-1], abs=1e-5)
    assert np.abs(vectors[0] - vectors[1]).max() > 1e-4


def test_the_pictures_tool_without_the_weights_says_where_they_were_looked_for(tmp_path, capsys, identity_score):
    code = identity_score.main(["pictures", "--images", str(tmp_path), "--models", str(tmp_path / "nowhere"), "--out", str(tmp_path / "out.json")])

    assert code == identity_score.EXIT_UNUSABLE
    assert "nowhere" in capsys.readouterr().err


def test_the_boxes_tool_writes_the_largest_face_of_each_image_into_a_copy_of_the_captions(tmp_path, monkeypatch, capsys, identity_score, backend_path):
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    Image.new("RGB", WIDE, (120, 90, 60)).save(dataset / "face.png")
    Image.new("RGB", NARROW, (10, 20, 30)).save(dataset / "none.png")
    captions = {"schema": 1, "items": [{"file": "face.png", "caption": "smiling", "face": [0, 0, 1, 1]}, {"file": "none.png", "caption": "a wall", "face": [0, 0, 1, 1]}]}
    (dataset / "captions.json").write_text(json.dumps(captions))
    detector = tmp_path / "detector.onnx"
    detector.write_bytes(b"d")
    monkeypatch.setattr(cv2.FaceDetectorYN, "create", lambda *arguments: Detector())
    out = tmp_path / "with-faces.json"

    assert identity_score.main(["boxes", "--dataset", str(dataset), "--detector", str(detector), "--out", str(out)]) == 0

    face, none = json.loads(out.read_text())["items"]
    assert face == {"file": "face.png", "caption": "smiling", "face": pytest.approx([10 / 128, 10 / 128, 90 / 128, 100 / 128], abs=1e-3)}
    assert none == {"file": "none.png", "caption": "a wall"}
    assert json.loads((dataset / "captions.json").read_text()) == captions
