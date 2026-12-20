import importlib.util
import json
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from PIL import Image

from src.platform.util import face_identity
from test_lora_trainer_support import PLUGIN_ROOT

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
