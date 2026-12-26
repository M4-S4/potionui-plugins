import copy
import importlib
import importlib.util
import json

import pytest
import torch
import torch._dynamo  # noqa: F401
import yaml
from PIL import Image
from safetensors.torch import load_file

from test_lora_trainer_moss_io import bf16_state, caption_encoder, vae_file, write  # noqa: F401
from test_lora_trainer_support import CHANNELS, PLUGIN_ROOT, engine  # noqa: F401

LATENT_CHANNELS = 128
WIDENED = ("video_embedder.weight", "final_linear_video.weight")
WEIGHT_STD = 0.05
SEED = 7
SQUARE = (64, 64)
WIDE = (64, 32)
IMAGES = {"0001.png": SQUARE, "0002.png": WIDE, "0003.png": SQUARE, "0004.png": WIDE}
BUCKETS = {SQUARE: (32, 32), WIDE: (32, 16)}
SAMPLE_SIDE = 32
CONFIG_FILE = "config.yaml"
EVENTS_FILE = "events.jsonl"
CHECKPOINTS = "checkpoints"
CACHE = "cache"
LORA_FILE = "lora.safetensors"
DATASET_SUFFIX = "-dataset"
TINY = {
    "run_id": "tiny-run",
    "seed": SEED,
    "weights.denoiser.format": "bf16",
    "dataset.caption_dropout": 0.25,
    "dataset.flip": True,
    "buckets.area": SAMPLE_SIDE * SAMPLE_SIDE,
    "buckets.step": 16,
    "lora.rank": 4,
    "lora.alpha": 4.0,
    "optimizer.lr": 1.0e-3,
    "training.batch_size": 2,
    "training.grad_accumulation": 2,
    "training.max_steps": 4,
    "checkpoints.every_steps": 5,
    "samples.every_steps": 0,
    "samples.steps": 2,
}


def example_config():
    spec = importlib.util.spec_from_file_location("lora_trainer_example_config", PLUGIN_ROOT / "tests" / "test_engine_config.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.EXAMPLE


def tiny_denoiser_state():
    state = bf16_state()
    generator = torch.Generator().manual_seed(SEED)
    for key in WIDENED:
        shape = [LATENT_CHANNELS if size == CHANNELS else size for size in state[key].shape]
        state[key] = (torch.randn(shape, generator=generator) * WEIGHT_STD).to(torch.bfloat16)
    return state


def write_image(path, size, seed):
    generator = torch.Generator().manual_seed(seed)
    pixels = torch.randint(0, 256, (size[1], size[0], 3), generator=generator, dtype=torch.uint8)
    Image.frombytes("RGB", size, bytes(pixels.flatten().tolist())).save(path)


def write_dataset(directory):
    directory.mkdir()
    for seed, (name, size) in enumerate(IMAGES.items()):
        write_image(directory / name, size, seed)
    items = [{"file": name, "caption": f"picture number {seed}"} for seed, name in enumerate(IMAGES)]
    (directory / "captions.json").write_text(json.dumps({"schema": 1, "items": items}), encoding="utf-8")
    return directory


def set_key(document, dotted, value):
    *parents, last = dotted.split(".")
    node = document
    for name in parents:
        node = node[name]
    node[last] = value


def write_config(run_dir, document, changes):
    document = copy.deepcopy(document)
    for dotted, value in changes.items():
        set_key(document, dotted, value)
    (run_dir / CONFIG_FILE).write_text(yaml.safe_dump(document), encoding="utf-8")


def dotted(changes):
    return {key.replace("__", "."): value for key, value in changes.items()}


def edit_config(run_dir, **changes):
    document = yaml.safe_load((run_dir / CONFIG_FILE).read_text(encoding="utf-8"))
    write_config(run_dir, document, dotted(changes))


@pytest.fixture(scope="module")
def denoiser_128(tmp_path_factory):
    return write(tmp_path_factory.mktemp("denoiser") / "dit.safetensors", tiny_denoiser_state())


def dataset_dir(run_dir):
    return run_dir.parent / f"{run_dir.name}{DATASET_SUFFIX}"


@pytest.fixture
def make_run(engine, denoiser_128, vae_file, caption_encoder, monkeypatch, tmp_path):
    monkeypatch.setattr(importlib.import_module("engine.families.moss_image_io"), "load_text_encoder", lambda path: caption_encoder)
    example = example_config()

    def build(name="run", **changes):
        run_dir = tmp_path / name
        run_dir.mkdir()
        dataset = write_dataset(dataset_dir(run_dir))
        paths = {
            "weights.denoiser.path": str(denoiser_128),
            "weights.vae.path": str(vae_file),
            "weights.text_encoder.path": str(tmp_path / "text_encoder.safetensors"),
            "dataset.version_dir": str(dataset),
        }
        write_config(run_dir, example, {**paths, **TINY, **dotted(changes)})
        return run_dir

    return build


def on_progress(monkeypatch, step, action):
    writer = importlib.import_module("engine.protocol").EventWriter
    emit = writer.emit

    def hooked(self, event_type, **fields):
        event = emit(self, event_type, **fields)
        if event_type == "progress" and fields["step"] == step:
            action()
        return event

    monkeypatch.setattr(writer, "emit", hooked)


def on_call(monkeypatch, name, action):
    module = importlib.import_module("engine.families.moss_image_io")
    original = getattr(module, name)
    calls = []

    def hooked(*args):
        calls.append(name)
        action(len(calls))
        return original(*args)

    monkeypatch.setattr(module, name, hooked)
    return calls


def request(run_dir, command):
    return lambda *args: importlib.import_module("engine.protocol").Control(run_dir).request(command)


def run(run_dir):
    return importlib.import_module("engine.loop").main(run_dir)


def events(run_dir):
    return [json.loads(line) for line in (run_dir / EVENTS_FILE).read_text(encoding="utf-8").splitlines()]


def of_type(found, event_type):
    return [event for event in found if event["type"] == event_type]


def finished(run_dir):
    return of_type(events(run_dir), "finished")[-1]


def cache_files(run_dir, kind):
    return sorted((run_dir / CACHE / kind).glob("*.safetensors"))


def checkpoint_steps(run_dir):
    return sorted(int(path.name.split("-")[1]) for path in (run_dir / CHECKPOINTS).iterdir() if (path / "complete").is_file())


def lora_weights(run_dir, step):
    return load_file(run_dir / CHECKPOINTS / f"step-{step:08d}" / LORA_FILE)
