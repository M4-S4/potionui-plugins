from types import SimpleNamespace

import pytest
from backend import cutouts
from PIL import Image

from .weight_support import write_header_file

SUBJECT = (255, 0, 0)
BACKGROUND = (0, 0, 255)


def model_entries(prefix=""):
    return {f"{prefix}{name}": ("F32", [2, 2]) for name in sorted(cutouts.MARKS)}


def scene(path, side=100, box=None):
    image = Image.new("RGB", (side, side), BACKGROUND)
    if box is not None:
        image.paste(SUBJECT, box)
    image.save(path)
    return path


class FakeMatting:
    def __init__(self):
        self.devices = []
        self.sizes = []
        self.loaded = []
        self.failures = {}

    def from_checkpoint(self, path):
        self.loaded.append(path)
        return self

    def to(self, device):
        self.devices.append(device)
        return self

    def cpu(self):
        return self

    def __call__(self, image):
        self.sizes.append(image.size)
        failure = self.failures.pop(len(self.sizes), None)
        if failure is not None:
            raise failure
        alpha = Image.new("L", image.size)
        alpha.putdata([255 if red > blue else 0 for red, _, blue in image.get_flattened_data()])
        return Image.merge("RGBA", (*image.split(), alpha))


@pytest.fixture
def cutter(roots, tmp_path, monkeypatch):
    from src.plugin_api import media, models

    folder = tmp_path / "matting-models"
    folder.mkdir()
    fake = FakeMatting()
    monkeypatch.setattr(media, "BackgroundMattingModel", fake)
    monkeypatch.setattr(models, "model_type_dirs", lambda model_type: [folder] if model_type == cutouts.MODEL_TYPE else [])
    return SimpleNamespace(matting=fake, folder=folder, install=lambda name="matting.safetensors": write_header_file(folder / name, model_entries()))
