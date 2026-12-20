import argparse
import json
import time
from pathlib import Path

from engine.protocol import ENCODING, EventWriter

OPTIONS_FILE = "fake_render.json"
PROMPTS = 2
SAMPLES_DIR = "samples"
RENDERS_DIR = "renders"
PNG = b"\x89PNG\r\n\x1a\nfake"
HANG_SECONDS = 600


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--render", required=True)
    parser.add_argument("--extra", type=int, default=0)
    arguments = parser.parse_args()
    run_dir = Path(arguments.run_dir)
    name = Path(arguments.render).name
    found = run_dir / OPTIONS_FILE
    options = json.loads(found.read_text(encoding=ENCODING)) if found.is_file() else {}
    events = EventWriter(run_dir / RENDERS_DIR / name)
    events.emit("started", render=name)
    events.emit("phase", phase="sampling")
    samples = run_dir / SAMPLES_DIR
    taken = [int(path.stem.rsplit("-", 1)[1]) for path in samples.glob(f"{name}-*.png")] if samples.is_dir() else []
    labels = list(range(max([PROMPTS - 1, *taken]) + 1, max([PROMPTS - 1, *taken]) + 1 + arguments.extra)) if arguments.extra else list(range(PROMPTS))
    events.emit("count", phase="sampling", done=0, total=len(labels))
    if options.get("outcome") == "hang":
        time.sleep(HANG_SECONDS)
    if options.get("outcome") == "die":
        return 3
    if options.get("outcome") == "fail":
        events.emit("error", **{"class": "out_of_memory", "message": "the device ran out of memory", "detail": {}})
        events.emit("finished", status="failed", step=0)
        return 1
    (run_dir / SAMPLES_DIR).mkdir(exist_ok=True)
    for done, label in enumerate(labels, 1):
        (run_dir / SAMPLES_DIR / f"{name}-{label}.png").write_bytes(PNG)
        events.emit("sample", step=0, path=f"{SAMPLES_DIR}/{name}-{label}.png", seed=label, prompt_index=label % PROMPTS)
        events.emit("count", phase="sampling", done=done, total=len(labels))
    events.emit("finished", status="done", step=0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
