import json
import math

import pytest

from backend import dataset_items, losses

from .dataset_support import ADMIN, OTHER, OWNER, make_user
from .result_support import finished  # noqa: F401
from .test_routes_runs import RUNS, data, published, refused, site, stops  # noqa: F401
from .weight_support import catalogue  # noqa: F401

ENTRIES = [{"file": "a.png", "item_id": "item-a"}, {"file": "b.png", "item_id": "item-b"}, {"file": "c.png", "item_id": "item-c"}]
LOW, HIGH = 0.1, 0.9


def sample(file, sigma, loss, step=1):
    return {"step": step, "file": file, "sigma": sigma, "loss": loss}


def by_file(summary):
    return {image["file"]: image for image in summary["images"]}


def test_an_image_is_scored_against_the_mean_loss_of_its_noise_band_and_the_images_come_hardest_first():
    records = [sample("a.png", LOW, 3.0), sample("b.png", LOW, 1.0), sample("a.png", HIGH, 1.0), sample("b.png", HIGH, 1.0)]

    summary = losses.summarize(records, ENTRIES)

    assert summary["samples"] == 4
    assert [image["file"] for image in summary["images"]] == ["a.png", "b.png"]
    first, second = summary["images"]
    assert (first["item_id"], first["samples"], first["relative"]) == ("item-a", 2, pytest.approx(1.25))
    assert first["bands"] == [pytest.approx(1.5), None, None, pytest.approx(1.0)]
    assert (second["relative"], second["bands"]) == (pytest.approx(0.75), [pytest.approx(0.5), None, None, pytest.approx(1.0)])


def test_the_four_noise_bands_split_sigma_in_quarters_that_hold_their_upper_bound_and_give_their_mean_loss_and_count():
    records = [sample("a.png", sigma, loss) for sigma, loss in ((0.25, 1.0), (0.2, 3.0), (0.5, 4.0), (0.75, 6.0), (1.0, 8.0), (0.76, 2.0))]

    summary = losses.summarize(records, ENTRIES)

    assert summary["bands"] == [
        {"low": 0.0, "high": 0.25, "mean": 2.0, "count": 2},
        {"low": 0.25, "high": 0.5, "mean": 4.0, "count": 1},
        {"low": 0.5, "high": 0.75, "mean": 6.0, "count": 1},
        {"low": 0.75, "high": 1.0, "mean": 5.0, "count": 2},
    ]


@pytest.mark.parametrize("record", [
    sample("gone.png", LOW, 1.0), sample("a.png", 0.0, 1.0), sample("a.png", 1.5, 1.0), sample("a.png", "x", 1.0),
    sample("a.png", LOW, -1.0), sample("a.png", LOW, math.inf), sample("a.png", LOW, None), sample("a.png", True, 1.0),
    {"step": 1, "file": "a.png"}, {"file": ["a.png"], "sigma": LOW, "loss": 1.0},
])
def test_a_sample_of_another_image_or_with_an_unusable_noise_level_or_loss_is_left_out(record):
    summary = losses.summarize([record, sample("b.png", LOW, 1.0)], ENTRIES)

    assert summary["samples"] == 1
    assert list(by_file(summary)) == ["b.png"]


def test_a_band_whose_mean_loss_is_zero_gives_no_ratio():
    records = [sample("c.png", LOW, 0.0), sample("a.png", LOW, 0.0), sample("a.png", HIGH, 2.0), sample("b.png", HIGH, 1.0)]

    summary = losses.summarize(records, ENTRIES)

    assert by_file(summary)["a.png"]["bands"] == [None, None, None, pytest.approx(4 / 3)]
    assert by_file(summary)["a.png"]["relative"] == pytest.approx(4 / 3)
    assert [(image["file"], image["relative"]) for image in summary["images"]][1:] == [("b.png", pytest.approx(2 / 3)), ("c.png", None)]


def test_no_sample_gives_empty_bands_and_no_image():
    summary = losses.summarize([], ENTRIES)

    assert summary["samples"] == 0
    assert [band["count"] for band in summary["bands"]] == [0, 0, 0, 0]
    assert all(band["mean"] is None for band in summary["bands"])
    assert summary["images"] == []


@pytest.fixture
def world(finished):  # noqa: F811
    return finished()


def write_losses(world, records):
    (world.folder / "loss.jsonl").write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")


def losses_url(world):
    return f"{RUNS}/{world.run['id']}/losses"


def test_the_losses_of_a_run_name_each_image_with_its_dataset_item_and_media_for_its_owner_and_an_admin(site, world, library):
    first, second, third = world.images
    write_losses(world, [sample(first, LOW, 3.0), sample(second, LOW, 1.0), sample(third, LOW, 2.0)])
    items = dataset_items.list_for(make_user(OWNER), world.version["dataset_id"])

    for user_id in (OWNER, ADMIN):
        summary = data(site(user_id).get(losses_url(world)))
        assert [image["file"] for image in summary["images"]] == [first, third, second]
        assert [image["item_id"] for image in summary["images"]] == [items[0]["id"], items[2]["id"], items[1]["id"]]
        assert [image["media_ref"] for image in summary["images"]] == [json.loads(items[index]["media_ref"]) for index in (0, 2, 1)]
        assert summary["dataset_id"] == world.version["dataset_id"]


def test_an_image_whose_item_left_the_dataset_keeps_its_scores_without_media(site, world):
    first = world.images[0]
    write_losses(world, [sample(first, LOW, 3.0)])
    item = dataset_items.list_for(make_user(OWNER), world.version["dataset_id"])[0]
    dataset_items.remove(make_user(OWNER), item["id"])

    (image,) = data(site().get(losses_url(world)))["images"]

    assert (image["file"], image["item_id"], image["media_ref"]) == (first, None, None)


def test_a_run_without_a_loss_log_has_no_image_and_another_user_cannot_read_the_losses(site, world):
    assert data(site().get(losses_url(world)))["images"] == []
    refused(site(OTHER).get(losses_url(world)), 404, "run_not_found")
