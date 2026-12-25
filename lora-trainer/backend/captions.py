import asyncio
import io
import json
import logging
import re
from dataclasses import dataclass, field

from PIL import Image, ImageOps
from src.plugin_api import generate_ulid

from . import caption_types, dataset_items, datasets, paths
from .engine_modules import captions as caption_text
from .errors import Conflict, TrainerError
from .recipes import RECIPES

MAX_IMAGE_BYTES = 5 * 1024 * 1024
JPEG_QUALITY = 90
SIDE_STEP = 0.8
ONE_FILE_CODES = ("media_unreadable", "media_unsupported", "empty_reply")
IDLE, RUNNING, DONE, CANCELLED, FAILED = "idle", "running", "done", "cancelled", "failed"
NO_VISION_MESSAGE = "No language model with vision is available to you, so captions cannot be written automatically."
UNREADABLE_MESSAGE = "The image of this item can no longer be read."
EMPTY_MESSAGE = "The language model wrote no caption."
UNEXPECTED_CODE = "captioning_failed"
UNEXPECTED_MESSAGE = "Captioning stopped on an unexpected error."
SEPARATORS = r"[\s,:;.\-]*"
CAPTION_BREAK = re.compile(r"\n\s*\n")
LIST_MARK = re.compile(r"^\s*(?:\d+[.)]|[-*])\s+")
MAX_CAPTIONS = 1 + dataset_items.MAX_VARIANTS
INSTRUCTIONS = {dataset_items.PROSE: "caption_instruction", dataset_items.TAGS: "tag_instruction", dataset_items.JSON: "json_instruction"}

log = logging.getLogger(__name__)


@dataclass
class Job:
    total: int
    style: str = dataset_items.PROSE
    rewrite: bool = False
    state: str = RUNNING
    done: int = 0
    failed: int = 0
    error: dict | None = None
    stopping: bool = False
    task: asyncio.Task | None = field(default=None, repr=False)

    def view(self):
        return {"state": self.state, "style": self.style, "total": self.total, "done": self.done, "failed": self.failed, "error": self.error}


JOBS = {}


def writer_state(user):
    from src.plugin_api import prompts

    status = prompts.prompt_writer_status(user.id)
    if status["available"] and status["vision"]:
        return {"available": True, "message": "", "name": status["name"]}
    return {"available": False, "message": status["message"] or NO_VISION_MESSAGE, "name": None}


def template(dataset):
    return f"{dataset['trigger_word']} {dataset['class_word']}, "


def full_caption(dataset, text):
    return template(dataset) + text.strip()


def _clean(dataset, text):
    trigger, class_word = (re.escape(dataset[key]) for key in ("trigger_word", "class_word"))
    leading = re.compile(rf"^(?:{trigger}(?:\s+{class_word})?\b|{class_word}(?=\s*[,:])){SEPARATORS}", re.IGNORECASE)
    line = " ".join(text.split())
    return leading.sub("", line)[: dataset_items.MAX_CAPTION].strip()


def _refused(code, message):
    from src.plugin_api.prompts import PromptWriteRefused

    return PromptWriteRefused(code, message)


def _encoded(image, side):
    copy = image.copy()
    copy.thumbnail((side, side))
    buffer = io.BytesIO()
    copy.save(buffer, format="JPEG", quality=JPEG_QUALITY)
    return buffer.getvalue()


def reduce(source, target, side=None):
    with Image.open(source) as opened:
        image = ImageOps.exif_transpose(opened).convert("RGB")
    side = side or max(image.size)
    data = _encoded(image, side)
    while len(data) > MAX_IMAGE_BYTES:
        side = int(side * SIDE_STEP)
        data = _encoded(image, side)
    target.write_bytes(data)


def _local(user, ref, storage):
    from src.plugin_api import media

    path = media.media_local_path(user, ref)
    if path is None or not path.resolve().is_relative_to(storage) or path.stat().st_size > MAX_IMAGE_BYTES:
        return None
    return path.resolve()


def _copy(user, ref):
    from src.plugin_api import media

    folder = paths.roots().tmp.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / generate_ulid()
    try:
        media.copy_media_file(user, ref, path)
        if path.stat().st_size > MAX_IMAGE_BYTES:
            reduce(path, path)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


def _image(user, ref, storage):
    from src.plugin_api import media

    try:
        local = _local(user, ref, storage)
        return (local, False) if local is not None else (_copy(user, ref), True)
    except (media.MediaRefError, OSError, Image.DecompressionBombError):
        raise _refused("media_unreadable", UNREADABLE_MESSAGE) from None


def _json_text(dataset, reply):
    caption = caption_text.structured(reply[reply.find("{"): reply.rfind("}") + 1])
    if caption is None:
        return ""
    text = caption_text.one_line({**caption, caption_text.HEADLINE: _clean(dataset, caption[caption_text.HEADLINE])})
    return text if len(text) <= dataset_items.MAX_JSON_CAPTION else ""


def _texts(dataset, reply, style):
    if style == dataset_items.JSON:
        return [text for text in [_json_text(dataset, reply)] if text]
    if style != dataset_items.PROSE:
        return [text for text in [_clean(dataset, reply)] if text]
    chunks = (_clean(dataset, LIST_MARK.sub("", chunk)) for chunk in CAPTION_BREAK.split(reply))
    return list(dict.fromkeys(text for text in chunks if text))[:MAX_CAPTIONS]


def instruction(dataset, style):
    return getattr(RECIPES[dataset["recipe"]], INSTRUCTIONS[style]).replace("{class_word}", dataset["class_word"])


async def caption_item(user, dataset, item, style=dataset_items.PROSE):
    from src.plugin_api import prompts

    storage = paths.storage_dir().resolve()
    path, temporary = await asyncio.to_thread(_image, user, json.loads(item["media_ref"]), storage)
    try:
        media = [{"value": path.relative_to(storage).as_posix(), "media_type": dataset_items.IMAGE}]
        reply = await prompts.write_prompt_for_preset(user.id, instruction(dataset, style), media=media)
    finally:
        if temporary:
            path.unlink(missing_ok=True)
    texts = _texts(dataset, reply["text"], style)
    if not texts:
        raise _refused("empty_reply", EMPTY_MESSAGE)
    return texts


def _to_write(item, style, rewrite):
    missing = style in caption_types.read(item) if rewrite else not dataset_items.caption_for(item, style)
    return item["state"] == dataset_items.ACTIVE and missing


def _pending(user, item_id, job):
    try:
        item = datasets.child(user, dataset_items.TABLE, item_id, "item")
    except TrainerError:
        return None
    return item if _to_write(item, job.style, job.rewrite) else None


async def _run(user, dataset, item_ids, job):
    from src.plugin_api.prompts import PromptWriteRefused

    try:
        for item_id in item_ids:
            if job.stopping:
                job.state = CANCELLED
                return
            item = _pending(user, item_id, job)
            if item is not None:
                try:
                    text, *variants = await caption_item(user, dataset, item, job.style)
                except PromptWriteRefused as refused:
                    if refused.code not in ONE_FILE_CODES:
                        raise
                    job.failed += 1
                    continue
                if _pending(user, item_id, job) is not None:
                    dataset_items.set_caption(user, item_id, text, job.style)
                    if job.style == dataset_items.PROSE:
                        dataset_items.set_variants(user, item_id, variants)
            job.done += 1
        job.state = DONE
    except PromptWriteRefused as refused:
        job.state, job.error = FAILED, {"code": refused.code, "message": str(refused)}
    except TrainerError as error:
        job.state, job.error = FAILED, {"code": error.code, "message": error.message}
    except Exception:
        log.exception("Captioning of dataset %s stopped", dataset["id"])
        job.state, job.error = FAILED, {"code": UNEXPECTED_CODE, "message": UNEXPECTED_MESSAGE}


async def start(user, dataset_id, style=dataset_items.PROSE, rewrite=False):
    dataset_items.check_style(style, tuple(INSTRUCTIONS))
    dataset = datasets.own(user, dataset_id)
    current = JOBS.get(dataset_id)
    if current is not None and current.state == RUNNING:
        raise Conflict("captioning_running", "Captions are already being written for this dataset")
    writer = writer_state(user)
    if not writer["available"]:
        raise Conflict("captioning_unavailable", writer["message"])
    item_ids = [item["id"] for item in dataset_items.list_for(user, dataset_id) if _to_write(item, style, rewrite)]
    job = Job(total=len(item_ids), style=style, rewrite=rewrite)
    JOBS[dataset_id] = job
    job.task = asyncio.get_running_loop().create_task(_run(user, dataset, item_ids, job))
    return job.view()


def keep(user, dataset_id):
    datasets.own(user, dataset_id)
    caption_types.keep(dataset_id)
    return state(user, dataset_id)


def cancel(user, dataset_id):
    datasets.own(user, dataset_id)
    job = JOBS.get(dataset_id)
    if job is not None and job.state == RUNNING:
        job.stopping = True
    return state(user, dataset_id)


def state(user, dataset_id):
    datasets.get(user, dataset_id)
    job = JOBS.get(dataset_id)
    return Job(total=0, state=IDLE).view() if job is None else job.view()
