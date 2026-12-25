from collections import Counter

from . import dataset_versions, identity, live_scores, losses, paths, runs
from .engine_modules import protocol


def for_run(user, run_id):
    run = runs.get(user, run_id)
    version = dataset_versions.existing(run["dataset_version_id"])
    present = losses.media_refs(version["dataset_id"])
    records = protocol.loss_records(paths.run_folder(run_id))
    step = records[-1].get("step") if records else None
    seen = Counter(record.get("file") for record in records)
    learning = {record.get("file") for record in records if record.get("step") == step}
    return {
        "step": step,
        "images": [
            {
                "file": item["file"], "item_id": item["item_id"], "media_ref": present.get(item["item_id"]),
                "times": seen[item["file"]], "learning": item["file"] in learning,
            }
            for item in dataset_versions.manifest(version["id"])["items"]
        ],
        "scores": live_scores.curve(run_id),
        "scored": live_scores.available(run),
        "likeness": identity.recipe_of(run).likeness,
    }
