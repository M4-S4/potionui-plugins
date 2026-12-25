import json
import math

from . import database, dataset_items, dataset_versions, paths, runs
from .engine_modules import config, protocol

BANDS = 4


def _usable(record, files):
    sigma, loss = record.get("sigma"), record.get("loss")
    return (
        isinstance(record.get("file"), str) and record["file"] in files
        and config.is_real(sigma) and 0 < sigma <= 1 and config.is_real(loss) and loss >= 0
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


def media_refs(dataset_id):
    found = database.rows(f"SELECT id, media_ref FROM {dataset_items.TABLE} WHERE dataset_id = ?", (dataset_id,))
    return {row["id"]: json.loads(row["media_ref"]) for row in found}


def for_run(user, run_id):
    run = runs.get(user, run_id)
    version = dataset_versions.existing(run["dataset_version_id"])
    manifest = dataset_versions.manifest(version["id"])
    summary = summarize(protocol.loss_records(paths.run_folder(run_id)), manifest["items"])
    present = media_refs(version["dataset_id"])
    for image in summary["images"]:
        if image["item_id"] not in present:
            image["item_id"] = None
        image["media_ref"] = present.get(image["item_id"])
    return {**summary, "dataset_id": version["dataset_id"]}
