import hashlib
import threading

from . import LOGGER, identity, live_scores, paths, runs
from .errors import Conflict, NotFound

FILMS_DIR = "films"
FPS = 24
HOLD_SECONDS = 0.7
FADE_SECONDS = 0.8
LAST_SECONDS = 2.5
LONGEST_SECONDS = 24.0
LARGEST_SIDE = 1024
MARGIN = 24
BAR_HEIGHT = 6
SHADE = (0, 0, 0, 150)
WHITE = (255, 255, 255, 255)
LOCK = threading.Lock()
TOO_SHORT = ("film_too_short", "The film needs the samples of at least two steps.")
NO_ENCODER = ("film_no_encoder", "The server has no video encoder, so the film cannot be made.")
FAILED = ("film_failed", "The film could not be made. The server log has the detail.")
NOT_FINISHED = ("run_not_finished", "This run has not finished training yet.")


def _size(path):
    from PIL import Image

    with Image.open(path) as image:
        ratio = min(1.0, LARGEST_SIDE / max(image.size))
        return tuple(max(2, int(side * ratio) // 2 * 2) for side in image.size)


def _picture(path, size, step, last):
    from PIL import Image, ImageDraw, ImageFont

    with Image.open(path) as opened:
        image = opened.convert("RGBA").resize(size, Image.Resampling.LANCZOS)
    layer = Image.new("RGBA", size)
    draw = ImageDraw.Draw(layer)
    font = ImageFont.load_default(max(14, size[1] // 28))
    text = f"Step {step}"
    left, top, right, bottom = draw.textbbox((MARGIN, MARGIN), text, font=font)
    draw.rounded_rectangle((left - 10, top - 8, right + 10, bottom + 8), 6, fill=SHADE)
    draw.text((MARGIN, MARGIN), text, font=font, fill=WHITE)
    draw.rectangle((0, size[1] - BAR_HEIGHT, size[0], size[1]), fill=SHADE)
    if step:
        draw.rectangle((0, size[1] - BAR_HEIGHT, size[0] * step // last, size[1]), fill=WHITE)
    return Image.alpha_composite(image, layer).convert("RGB")


def _frames(pictures):
    from PIL import Image

    count = len(pictures)
    size, last = _size(pictures[0][1]), pictures[-1][0]
    pace = min(1.0, (LONGEST_SECONDS - LAST_SECONDS) / ((HOLD_SECONDS + FADE_SECONDS) * (count - 1)))
    hold, fade = (max(1, round(seconds * pace * FPS)) for seconds in (HOLD_SECONDS, FADE_SECONDS))
    shown = _picture(pictures[0][1], size, pictures[0][0], last)
    for step, path in pictures[1:]:
        following = _picture(path, size, step, last)
        yield from (shown for _ in range(hold))
        yield from (Image.blend(shown, following, number / (fade + 1)) for number in range(1, fade + 1))
        shown = following
    yield from (shown for _ in range(round(LAST_SECONDS * FPS)))


def _encode(pictures, target):
    import numpy
    from src.plugin_api import media

    staged = target.with_name(f"part-{target.name}")
    writer = None
    try:
        for frame in _frames(pictures):
            if writer is None:
                writer = media.StreamingMp4Writer(staged, *frame.size, FPS)
            writer.write(numpy.asarray(frame))
        writer.close()
    except media.FFmpegNotFoundError:
        raise Conflict(*NO_ENCODER) from None
    except (OSError, RuntimeError):
        LOGGER.exception("The film %s could not be made", target.name)
        if writer is not None:
            writer.abort()
        staged.unlink(missing_ok=True)
        raise Conflict(*FAILED) from None
    staged.replace(target)


def make(user, run_id, index):
    run = runs.get(user, run_id)
    if run["state"] not in runs.TRAINED:
        raise Conflict(*NOT_FINISHED)
    if index >= len(run["config"]["samples"]["seeds"]):
        raise NotFound("sample_not_found", "This sample does not exist.")
    pictures = [(step, files[index]) for step, files in live_scores.rounds(run).items()]
    if len(pictures) < 2:
        raise Conflict(*TOO_SHORT)
    marks = [f"{path.name}:{path.stat().st_mtime_ns}" for _, path in pictures]
    folder = paths.run_folder(run_id) / FILMS_DIR
    target = folder / f"{index}-{hashlib.sha256('|'.join(marks).encode()).hexdigest()[:16]}.mp4"
    with LOCK:
        if not target.is_file():
            folder.mkdir(exist_ok=True)
            for older in folder.glob(f"{index}-*.mp4"):
                older.unlink()
            _encode(pictures, target)
    return target
