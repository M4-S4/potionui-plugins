import argparse
import json
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw

BACKGROUND = (255, 255, 255)
INK = (0, 0, 0)
PADDING = 4
SAMPLE_NAME = re.compile(r"step-(\d+)-(\d+)\.png")
EXIT_OK, EXIT_UNUSABLE = 0, 2
UNUSABLE_ERRORS = (OSError, ValueError)


def text_size(draw, text):
    left, top, right, bottom = draw.textbbox((0, 0), text)
    return right - left, bottom - top


def grid(rows, row_labels, column_labels, cell=None):
    if len({len(row) for row in rows}) > 1:
        raise ValueError("rows have different lengths")
    if cell is None:
        first = next((path for row in rows for path in row if path is not None), None)
        if first is None:
            raise ValueError("no image to size the cells")
        with Image.open(first) as image:
            cell = image.size
    width, height = cell
    measure = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    left = max([text_size(measure, label)[0] for label in row_labels], default=0) + 2 * PADDING
    top = max([text_size(measure, label)[1] for label in column_labels], default=0) + 2 * PADDING
    columns = len(rows[0]) if rows else 0
    sheet = Image.new("RGB", (left + columns * width, top + len(rows) * height), BACKGROUND)
    draw = ImageDraw.Draw(sheet)
    for index, label in enumerate(column_labels):
        draw.text((left + index * width + PADDING, PADDING), label, fill=INK)
    for index, label in enumerate(row_labels):
        draw.text((PADDING, top + index * height + PADDING), label, fill=INK)
    for row_index, row in enumerate(rows):
        for column_index, path in enumerate(row):
            if path is not None:
                with Image.open(path) as image:
                    sheet.paste(image.convert("RGB").resize(cell), (left + column_index * width, top + row_index * height))
    return sheet


def run_layout(run_dir):
    found = {}
    for path in (Path(run_dir) / "samples").iterdir():
        match = SAMPLE_NAME.fullmatch(path.name)
        if match:
            found[(int(match[2]), int(match[1]))] = path
    prompts = sorted({prompt for prompt, _ in found})
    steps = sorted({step for _, step in found})
    rows = [[found.get((prompt, step)) for step in steps] for prompt in prompts]
    return rows, [f"prompt {prompt}" for prompt in prompts], [f"step {step}" for step in steps]


def pair_layout(without_dir, with_dir):
    sides = [Path(without_dir), Path(with_dir)]
    names = sorted({path.name for side in sides for path in side.iterdir() if path.is_file()})
    rows = [[(side / name) if (side / name).is_file() else None for side in sides] for name in names]
    return rows, names, ["without", "with"]


def build(layout, out):
    rows, row_labels, column_labels = layout
    sheet = grid(rows, row_labels, column_labels)
    sheet.save(out)
    print(json.dumps({"out": out, "rows": len(rows), "columns": len(column_labels), "size": list(sheet.size)}))
    return EXIT_OK


def parser():
    root = argparse.ArgumentParser()
    commands = root.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("--run-dir", required=True)
    run.add_argument("--out", required=True)
    run.set_defaults(layout=lambda args: run_layout(args.run_dir))
    pairs = commands.add_parser("pairs")
    pairs.add_argument("--without", required=True)
    pairs.add_argument("--with", dest="with_dir", required=True)
    pairs.add_argument("--out", required=True)
    pairs.set_defaults(layout=lambda args: pair_layout(args.without, args.with_dir))
    return root


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        return build(args.layout(args), args.out)
    except UNUSABLE_ERRORS as error:
        print(f"unusable input: {error}", file=sys.stderr)
        return EXIT_UNUSABLE


if __name__ == "__main__":
    raise SystemExit(main())
