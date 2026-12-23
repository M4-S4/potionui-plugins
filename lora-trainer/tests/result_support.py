from pathlib import Path
from types import SimpleNamespace

import pytest
import torch
from backend import dataset_items, dataset_versions, datasets, monitor, paths, run_config, runs
from engine.checkpoint import CHECKPOINTS_DIR, LORA_FILE, step_name
from engine.export import save_lora
from engine.run_files import PNG_SUFFIX, SAMPLES_DIR
from PIL import Image

from .dataset_support import OWNER, make_user
from .run_support import walk
from .test_run_config import FOUND, TYPES, compose
from .weight_support import moss_file

STEPS = (100, 200)
IMAGES = 3
SAMPLE_SIDE = 8
SCORE = 0.9
FACE_MODELS = ("face_detector", "face_embedder")
PENDING = "pending"


def lora_state():
    return {
        "lora_unet_layers_0_proj_o.lora_down.weight": torch.arange(8, dtype=torch.float32).reshape(2, 4),
        "lora_unet_layers_0_proj_o.lora_up.weight": torch.ones(4, 2, dtype=torch.float32),
        "lora_unet_layers_0_proj_o.alpha": torch.tensor(2.0),
    }


def sample_name(step, index):
    return f"{step_name(step)}-{index}{PNG_SUFFIX}"


def sample_path(step, index):
    return f"{SAMPLES_DIR}/{sample_name(step, index)}"


def checkpoint_path(step):
    return f"{CHECKPOINTS_DIR}/{step_name(step)}"


class FakeFaces:
    def __init__(self):
        self.faces = {}
        self.detected = []
        self.embedded = []
        self.available = True

    def show(self, name, *faces):
        self.faces[name] = list(faces)

    def box(self, index, side):
        return {"x": 0, "y": 0, "width": side, "height": side, "score": SCORE, "landmarks": [[float(index), 0.0]] * 5}

    def detect(self, images, min_score=0.5):
        names = [Path(image).name for image in images]
        self.detected.append(names)
        return [[self.box(index, side) for index, (side, _) in enumerate(self.faces.get(name, ()))] for name in names]

    def embed(self, faces):
        pairs = [(Path(image).name, int(landmarks[0][0])) for image, landmarks in faces]
        self.embedded.append([name for name, _ in pairs])
        return [list(self.faces[name][index][1]) for name, index in pairs]

    def model(self):
        return {"model": "fake", "available": self.available}


class FakeGenerations:
    def __init__(self):
        self.submitted = []
        self.keys = {}
        self.states = {}
        self.error = None

    async def submit(self, user, request):
        self.submitted.append((user.id, request))
        if self.error is not None:
            raise self.error
        generation_id = self.keys.setdefault((user.id, request["idempotency_key"]), f"generation-{len(self.keys) + 1}")
        self.states.setdefault(generation_id, (user.id, PENDING))
        return {"generation_id": generation_id, "status": PENDING, "queue_position": 0}

    def state(self, user, generation_id):
        from src.plugin_api import AccountType, generation

        owner, status = self.states.get(generation_id, (None, None))
        if owner is None or (owner != user.id and user.account_type != AccountType.ADMIN):
            raise generation.GenerationNotFoundException(f"Generation '{generation_id}' not found")
        return {"id": generation_id, "status": status, "progress": None}


@pytest.fixture
def generations(monkeypatch):
    from src.plugin_api import generation

    fake = FakeGenerations()
    monkeypatch.setattr(generation, "submit_generation", fake.submit)
    monkeypatch.setattr(generation, "generation_state", fake.state)
    return fake


@pytest.fixture
def faces(monkeypatch):
    from src.plugin_api import media

    fake = FakeFaces()
    monkeypatch.setattr(media, "detect_faces", fake.detect)
    monkeypatch.setattr(media, "embed_faces", fake.embed)
    for name in FACE_MODELS:
        monkeypatch.setattr(media, name, fake.model)
    return fake


@pytest.fixture
def finished(trainers, library, catalogue, monkeypatch):
    for role, entry in FOUND.items():
        catalogue.add(entry["model_id"], TYPES[role], entry["sha256"], build=moss_file if role == "denoiser" else None)

    def make(owner=OWNER, steps=STEPS, images=IMAGES, recipe="character", side=16):
        user = make_user(owner)
        dataset = datasets.create(user, "Portraits", recipe, "zxq", "woman")
        refs = [library.image(owner, f"{owner}-{number}.png", size=(side, side), color=(number * 40, 0, 0)) for number in range(images)]
        for item in dataset_items.add(user, dataset["id"], refs)["added"]:
            dataset_items.set_caption(user, item["id"], "smiling")
        with monkeypatch.context() as patch:
            from src.plugin_api import media

            patch.setattr(media, "detect_faces", lambda images, min_score=0.5: [[] for _image in images])
            version = dataset_versions.freeze(user, dataset["id"])
        version_dir = paths.version_dir(paths.roots(), dataset["id"], version["id"])
        run = runs.insert(owner, version["id"], FOUND["denoiser"]["model_id"], FOUND["denoiser"]["sha256"], compose())
        folder = monitor.folder(run["id"])
        folder.mkdir(parents=True)
        run_config.write(run, folder)
        walk(run, runs.TRAINING)
        prompts = len(run["config"]["samples"]["prompts"])
        (folder / SAMPLES_DIR).mkdir()
        for step in steps:
            (folder / checkpoint_path(step)).mkdir(parents=True)
            save_lora(folder / checkpoint_path(step) / LORA_FILE, lora_state(), {})
            for index in range(prompts):
                Image.new("RGB", (SAMPLE_SIDE, SAMPLE_SIDE), (0, index * 40, 0)).save(folder / sample_path(step, index))
        runs.absorb(run["id"], events_offset=0, checkpoints=[(step, checkpoint_path(step)) for step in steps])
        runs.transition(run["id"], runs.SELECTING)
        return SimpleNamespace(
            run=runs.find(run["id"]),
            folder=folder,
            version=version,
            images=sorted(path.name for path in version_dir.iterdir() if path.suffix == PNG_SUFFIX),
            prompts=prompts,
            checkpoints={row["step"]: row for row in runs.checkpoints_of(run["id"])},
        )

    return make
