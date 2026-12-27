import base64
import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path

import torch
from safetensors.torch import load_file, save_file

from .errors import EngineError

CHECKPOINTS_DIR = "checkpoints"
STEP_PREFIX = "step-"
STEP_DIGITS = 8
STEP_PATTERN = re.compile(STEP_PREFIX + r"(\d{" + str(STEP_DIGITS) + r",})")
TEMPORARY_PREFIX = ".tmp-"
LORA_FILE = "lora.safetensors"
LIVE_FILE = "live.safetensors"
OPTIMIZER_FILE = "optimizer.pt"
TRAINER_FILE = "trainer_state.json"
COMPLETE_FILE = "complete"
RESUME_FILES = (OPTIMIZER_FILE, LIVE_FILE)
MERGED_PREFIX = "merged-"
MERGED_SEPARATOR = "-"
MERGE_FILE = "merge.json"
MERGED_STEPS = "steps"
ALPHA = "alpha"
ENCODING = "utf-8"


def step_name(step):
    return f"{STEP_PREFIX}{step:0{STEP_DIGITS}d}"


def remove_leftovers(checkpoints):
    for path in checkpoints.iterdir():
        if path.name.startswith(TEMPORARY_PREFIX):
            shutil.rmtree(path)


def _staging(run_dir):
    checkpoints = Path(run_dir) / CHECKPOINTS_DIR
    checkpoints.mkdir(parents=True, exist_ok=True)
    remove_leftovers(checkpoints)
    return checkpoints, Path(tempfile.mkdtemp(prefix=TEMPORARY_PREFIX, dir=checkpoints))


def _save_lora(lora_state, staging, file_name=LORA_FILE):
    save_file({name: tensor.contiguous() for name, tensor in lora_state.items()}, staging / file_name)


def _publish(checkpoints, staging, final):
    (staging / COMPLETE_FILE).touch()
    if final.exists():
        retired = Path(tempfile.mkdtemp(prefix=TEMPORARY_PREFIX, dir=checkpoints))
        final.rename(retired / final.name)
        staging.rename(final)
        shutil.rmtree(retired)
    else:
        staging.rename(final)
    return final


def write_checkpoint(run_dir, step, lora_state, optimizer_state, trainer_state, live_state=None):
    checkpoints, staging = _staging(run_dir)
    _save_lora(lora_state, staging)
    if live_state is not None:
        _save_lora(live_state, staging, LIVE_FILE)
    torch.save(optimizer_state, staging / OPTIMIZER_FILE)
    (staging / TRAINER_FILE).write_text(json.dumps(trainer_state), encoding=ENCODING)
    return _publish(checkpoints, staging, checkpoints / step_name(step))


def _step_of(path):
    match = STEP_PATTERN.fullmatch(Path(path).name)
    if match is None:
        raise EngineError("internal", f"{Path(path).name} is not a step checkpoint", {"path": str(path)})
    return int(match.group(1))


def _mean(name, tensors):
    first = tensors[0]
    if any(tensor.shape != first.shape or tensor.dtype != first.dtype for tensor in tensors):
        raise EngineError("internal", f"the checkpoints disagree on the shape of {name}", {"tensor": name})
    if name.rsplit(".", 1)[-1] == ALPHA:
        if any(not torch.equal(tensor, first) for tensor in tensors):
            raise EngineError("internal", f"the checkpoints disagree on {name}", {"tensor": name})
        return first
    return (sum(tensor.float() for tensor in tensors) / len(tensors)).to(first.dtype)


def merge_checkpoints(run_dir, folders):
    ordered = sorted(folders, key=_step_of)
    states = [load_file(Path(folder) / LORA_FILE, device="cpu") for folder in ordered]
    names = set(states[0])
    if any(set(state) != names for state in states):
        raise EngineError("internal", "the checkpoints do not hold the same tensors", {})
    merged = {name: _mean(name, [state[name] for state in states]) for name in sorted(names)}
    steps = [_step_of(folder) for folder in ordered]
    checkpoints, staging = _staging(run_dir)
    _save_lora(merged, staging)
    (staging / MERGE_FILE).write_text(json.dumps({MERGED_STEPS: steps}), encoding=ENCODING)
    return _publish(checkpoints, staging, checkpoints / merged_name(steps))


def load_lora(path):
    found = Path(path) / LORA_FILE
    if not found.is_file():
        raise EngineError("config", f"checkpoint {Path(path).name} has no LoRA file", {"path": str(path)})
    return load_file(found, device="cpu")


def load_init(init):
    path = Path(init.path or "")
    if not path.is_file():
        raise EngineError("config", "the LoRA this run starts from is missing", {"path": str(path)})
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != init.sha256:
            raise EngineError("config", "the LoRA this run starts from is not the file chosen at its creation", {"path": str(path)})
    return load_file(path, device="cpu")


def steps_of(path):
    return merged_steps(path) or [_step_of(path)]


def merged_name(steps):
    return MERGED_PREFIX + MERGED_SEPARATOR.join(map(step_name, steps))


def merged_steps(path):
    found = Path(path) / MERGE_FILE
    return json.loads(found.read_text(encoding=ENCODING))[MERGED_STEPS] if found.is_file() else None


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


def load_live(path):
    return load_file(Path(path) / LIVE_FILE, device="cpu")


def generator_state(generator):
    return base64.b64encode(bytes(generator.get_state().tolist())).decode("ascii")


def restore_generator(generator, state):
    generator.set_state(torch.frombuffer(bytearray(base64.b64decode(state)), dtype=torch.uint8))


def drop_older_resume_files(path):
    for older in path.parent.iterdir():
        match = STEP_PATTERN.fullmatch(older.name)
        if match and int(match.group(1)) < _step_of(path):
            for name in RESUME_FILES:
                (older / name).unlink(missing_ok=True)
