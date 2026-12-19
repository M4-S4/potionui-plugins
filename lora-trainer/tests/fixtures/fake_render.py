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
    arguments = parser.parse_args()
    run_dir = Path(arguments.run_dir)
    name = Path(arguments.render).name
    found = run_dir / OPTIONS_FILE
    options = json.loads(found.read_text(encoding=ENCODING)) if found.is_file() else {}
    events = EventWriter(run_dir / RENDERS_DIR / name)
    events.emit("started", render=name)
    events.emit("phase", phase="sampling")
    events.emit("count", phase="sampling", done=0, total=PROMPTS)
    if options.get("outcome") == "hang":
        time.sleep(HANG_SECONDS)
    if options.get("outcome") == "die":
        return 3
    if options.get("outcome") == "fail":
        events.emit("error", **{"class": "out_of_memory", "message": "the device ran out of memory", "detail": {}})
        events.emit("finished", status="failed", step=0)
        return 1
    (run_dir / SAMPLES_DIR).mkdir(exist_ok=True)
    for index in range(PROMPTS):
        (run_dir / SAMPLES_DIR / f"{name}-{index}.png").write_bytes(PNG)
        events.emit("sample", step=0, path=f"{SAMPLES_DIR}/{name}-{index}.png", seed=index, prompt_index=index)
        events.emit("count", phase="sampling", done=index + 1, total=PROMPTS)
    events.emit("finished", status="done", step=0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
