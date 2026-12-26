import hashlib
import json
import threading
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import psutil

from . import LOGGER, gpu_guard, paths, runs
from .engine_modules import families

FOLDER = "cutouts"
LAYOUT = "1"
MODEL_TYPE = "detection_segm"
SUFFIX = ".safetensors"
WRAPPERS = ("module.", "_orig_mod.")
MARKS = frozenset(("bb.layers.0.blocks.0.attn.qkv.weight", "squeeze_module.0.conv_in.weight"))
READ_SIDE = 1024
KEPT_SIDE = 512
SOLID = 128
OPAQUE = 255
EMPTY_SHARE = 0.001
GRAY = (128, 128, 128)
CPU = "cpu"
CUDA = "cuda"
FREE_MIB = 6000
FREE_RAM_BYTES = 8 * 1024 ** 3
MISSING = "No background removal model is on this server"
LOCK = threading.Lock()


@dataclass(frozen=True)
class Cutout:
    share: float
    path: Path | None


def _bare(name):
    while (wrapper := next((prefix for prefix in WRAPPERS if name.startswith(prefix)), None)) is not None:
        name = name[len(wrapper):]
    return name


@lru_cache(maxsize=64)
def _removes_backgrounds(path, _size, _changed):
    try:
        tensors = families.headers.read_header(path, lambda name, reason: ValueError(f"{name} {reason}"))
    except ValueError:
        return False
    return MARKS <= {_bare(name) for name in tensors}


def model_file():
    from src.plugin_api import models

    for folder in models.model_type_dirs(MODEL_TYPE):
        for path in sorted(Path(folder).rglob(f"*{SUFFIX}")):
            facts = path.stat()
            if _removes_backgrounds(path, facts.st_size, facts.st_mtime_ns):
                return path
    return None


def fits_in_memory():
    return psutil.virtual_memory().available >= FREE_RAM_BYTES


def _device():
    import torch
    from src.plugin_api import generation

    from . import renders

    if not torch.cuda.is_available() or generation.generation_active() or renders.busy() or runs.in_states(runs.ACTIVE):
        return CPU
    return CUDA if (gpu_guard.free_mib() or 0) >= FREE_MIB else CPU


def _key(image, model):
    facts = model.stat()
    digest = hashlib.sha256(json.dumps([LAYOUT, model.name, facts.st_size, facts.st_mtime_ns]).encode("utf-8"))
    digest.update(Path(image).read_bytes())
    return digest.hexdigest()


def _known(folder, key):
    try:
        facts = json.loads((folder / f"{key}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    path = folder / f"{key}.png" if facts["subject"] else None
    return Cutout(facts["share"], path) if path is None or path.is_file() else None


def _opened(image):
    from PIL import Image, ImageOps

    with Image.open(image) as source:
        picture = ImageOps.exif_transpose(source).convert("RGB")
    picture.thumbnail((READ_SIDE, READ_SIDE), Image.Resampling.LANCZOS)
    return picture


def _on_gray(matted, box):
    from PIL import Image

    subject = matted.crop(box)
    subject.thumbnail((KEPT_SIDE, KEPT_SIDE), Image.Resampling.LANCZOS)
    side = max(subject.size)
    square = Image.new("RGB", (side, side), GRAY)
    square.paste(subject, ((side - subject.width) // 2, (side - subject.height) // 2), subject)
    return square


def _replace(path, write):
    staged = path.with_name(f"{path.name}.tmp")
    write(staged)
    staged.replace(path)


def _cut(matting, image, folder, key):
    from PIL import ImageStat

    matted = matting(_opened(image))
    alpha = matted.getchannel("A")
    share = ImageStat.Stat(alpha).mean[0] / OPAQUE
    box = alpha.point(lambda value: OPAQUE * (value >= SOLID)).getbbox()
    subject = box is not None and share >= EMPTY_SHARE
    if subject:
        _replace(folder / f"{key}.png", lambda path: _on_gray(matted, box).save(path, format="PNG"))
    _replace(folder / f"{key}.json", lambda path: path.write_text(json.dumps({"share": share, "subject": subject}), encoding="utf-8"))


def _cut_all(model, missing, folder, device):
    from src.plugin_api import media

    matting = media.BackgroundMattingModel.from_checkpoint(model)
    try:
        matting.to(device)
        for key, image in missing.items():
            _cut(matting, image, folder, key)
    finally:
        matting.cpu()


def _compute(model, missing, folder):
    import torch

    device = _device()
    try:
        _cut_all(model, missing, folder, device)
    except torch.cuda.OutOfMemoryError:
        if device == CPU:
            raise
        LOGGER.warning("The graphics card had no room to cut the subjects out, the processor does it")
        torch.cuda.empty_cache()
        _cut_all(model, {key: image for key, image in missing.items() if _known(folder, key) is None}, folder, CPU)
    else:
        if device == CUDA:
            torch.cuda.empty_cache()


def of(images):
    model = model_file()
    if model is None:
        raise FileNotFoundError(MISSING)
    folder = paths.roots().cache / FOLDER
    keys = [_key(image, model) for image in images]
    with LOCK:
        folder.mkdir(parents=True, exist_ok=True)
        missing = {key: image for key, image in zip(keys, images) if _known(folder, key) is None}
        if missing:
            _compute(model, missing, folder)
        return [_known(folder, key) for key in keys]


def shares(images):
    return [found.share if found.path else 0.0 for found in of(images)]
