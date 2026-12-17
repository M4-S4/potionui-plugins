import base64
import json
import re
import shutil
import tempfile
from pathlib import Path

import torch
from safetensors.torch import load_file, save_file

from engine.errors import EngineError

CHECKPOINTS_DIR = "checkpoints"
STEP_PREFIX = "step-"
STEP_DIGITS = 8
STEP_PATTERN = re.compile(STEP_PREFIX + r"(\d{" + str(STEP_DIGITS) + r",})")
TEMPORARY_PREFIX = ".tmp-"
LORA_FILE = "lora.safetensors"
OPTIMIZER_FILE = "optimizer.pt"
TRAINER_FILE = "trainer_state.json"
COMPLETE_FILE = "complete"
ENCODING = "utf-8"


def step_name(step):
    return f"{STEP_PREFIX}{step:0{STEP_DIGITS}d}"


def remove_leftovers(checkpoints):
    for path in checkpoints.iterdir():
        if path.name.startswith(TEMPORARY_PREFIX):
            shutil.rmtree(path)


def write_checkpoint(run_dir, step, lora_state, optimizer_state, trainer_state):
    checkpoints = Path(run_dir) / CHECKPOINTS_DIR
    checkpoints.mkdir(parents=True, exist_ok=True)
    remove_leftovers(checkpoints)
    staging = Path(tempfile.mkdtemp(prefix=TEMPORARY_PREFIX, dir=checkpoints))
    save_file({name: tensor.contiguous() for name, tensor in lora_state.items()}, staging / LORA_FILE)
    torch.save(optimizer_state, staging / OPTIMIZER_FILE)
    (staging / TRAINER_FILE).write_text(json.dumps(trainer_state), encoding=ENCODING)
    (staging / COMPLETE_FILE).touch()
    final = checkpoints / step_name(step)
    if final.exists():
        retired = Path(tempfile.mkdtemp(prefix=TEMPORARY_PREFIX, dir=checkpoints))
        final.rename(retired / final.name)
        staging.rename(final)
        shutil.rmtree(retired)
    else:
        staging.rename(final)
    return final


def latest_complete(run_dir):
    checkpoints = Path(run_dir) / CHECKPOINTS_DIR
    if not checkpoints.is_dir():
        return None
    found = []
    for path in checkpoints.iterdir():
        match = STEP_PATTERN.fullmatch(path.name)
        if match and (path / COMPLETE_FILE).is_file():
            found.append((int(match.group(1)), path))
    return max(found, default=None)


def load_checkpoint(path):
    path = Path(path)
    if not (path / COMPLETE_FILE).is_file():
        raise EngineError("internal", f"checkpoint {path.name} has no {COMPLETE_FILE} marker", {"path": str(path)})
    lora_state = load_file(path / LORA_FILE, device="cpu")
    optimizer_state = torch.load(path / OPTIMIZER_FILE, weights_only=True, map_location="cpu")
    trainer_state = json.loads((path / TRAINER_FILE).read_text(encoding=ENCODING))
    return lora_state, optimizer_state, trainer_state


def generator_state(generator):
    return base64.b64encode(bytes(generator.get_state().tolist())).decode("ascii")


def restore_generator(generator, state):
    generator.set_state(torch.frombuffer(bytearray(base64.b64decode(state)), dtype=torch.uint8))
