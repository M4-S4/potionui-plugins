import json
import math

from . import dataset_items, dataset_versions, monitor, run_config, runs

if __name__.count(".") >= 2:
    from ..engine.protocol import loss_records
else:
    from engine.protocol import loss_records

BANDS = 4


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _usable(record, files):
    sigma, loss = record.get("sigma"), record.get("loss")
    return (
        isinstance(record.get("file"), str) and record["file"] in files
        and _number(sigma) and 0 < sigma <= 1 and _number(loss) and loss >= 0
    )


def _band(sigma):
    return min(math.ceil(sigma * BANDS) - 1, BANDS - 1)


def _mean(values):
    return sum(values) / len(values) if values else None


def summarize(records, entries):
    files = {entry["file"]: entry["item_id"] for entry in entries}
    kept = [(record["file"], _band(record["sigma"]), record["loss"]) for record in records if _usable(record, files)]
    losses = [[loss for _, band, loss in kept if band == number] for number in range(BANDS)]
    means = [_mean(values) for values in losses]
    ratios = {}
    for file, band, loss in kept:
        ratios.setdefault(file, [[] for _ in range(BANDS)])
        if means[band]:
            ratios[file][band].append(loss / means[band])
    images = [
        {
            "file": file, "item_id": files[file], "samples": sum(1 for name, _, _ in kept if name == file),
            "relative": _mean([ratio for band in bands for ratio in band]), "bands": [_mean(band) for band in bands],
        }
        for file, bands in ratios.items()
    ]
    images.sort(key=lambda image: -1 if image["relative"] is None else image["relative"], reverse=True)
    return {
        "samples": len(kept),
        "bands": [
            {"low": number / BANDS, "high": (number + 1) / BANDS, "mean": means[number], "count": len(losses[number])}
            for number in range(BANDS)
        ],
        "images": images,
    }


def _items(dataset_id):
    from src.plugin_api import db

    with db.get_cursor() as cursor:
        cursor.execute(f"SELECT id, media_ref FROM {dataset_items.TABLE} WHERE dataset_id = ?", (dataset_id,))
        return {row["id"]: json.loads(row["media_ref"]) for row in cursor.fetchall()}


def for_run(user, run_id):
    run = runs.get(user, run_id)
    version = run_config.version_of(run["dataset_version_id"])
    folder = run_config.version_folder(run["dataset_version_id"])
    manifest = json.loads((folder / dataset_versions.MANIFEST_FILE).read_text(encoding="utf-8"))
    summary = summarize(loss_records(monitor.folder(run_id)), manifest["items"])
    present = _items(version["dataset_id"])
    for image in summary["images"]:
        if image["item_id"] not in present:
            image["item_id"] = None
        image["media_ref"] = present.get(image["item_id"])
    return {**summary, "dataset_id": version["dataset_id"]}
