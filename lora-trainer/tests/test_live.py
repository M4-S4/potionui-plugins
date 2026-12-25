import pytest
from backend import film, live_scores, monitor, runs
from engine import protocol
from PIL import Image

from .dataset_support import OTHER
from .result_support import FakeFaces, faces, finished, sample_name, sample_path  # noqa: F401
from .run_support import at
from .test_routes_runs import RUNS, data, published, refused, site, stops  # noqa: F401
from .weight_support import catalogue  # noqa: F401

LARGE = 10
TRAINING = {"type": protocol.PHASE, "phase": protocol.TRAINING}


class Now:
    def __init__(self, target, args, daemon):
        self.start = lambda: target(*args)


@pytest.fixture
def world(finished, faces):  # noqa: F811
    world = finished(steps=(0, 100, 200))
    for image in world.images:
        faces.show(image, (LARGE, (1.0, 0.0)))
    for step, vector in ((0, (0.0, 1.0)), (100, (3.0, 4.0)), (200, (1.0, 0.0))):
        for index in range(world.prompts):
            faces.show(sample_name(step, index), (LARGE, vector))
    return world


def live(site, world, user=None):  # noqa: F811
    client = site() if user is None else site(user)
    return client.get(f"{RUNS}/{world.run['id']}/live")


def log_steps(world, *steps):
    records = [{"step": number, "file": file, "sigma": 0.5, "loss": 0.1} for number, files in enumerate(steps, 1) for file in files]
    protocol.LossLog(world.folder).write(records)


def test_the_live_view_marks_the_images_of_the_last_step_and_counts_how_often_each_was_learned(site, world):  # noqa: F811
    first, second, third = world.images
    log_steps(world, [first], [second], [first, second])

    found = data(live(site, world))

    assert (found["step"], found["likeness"], found["scored"], found["scores"]) == (3, "face", True, [])
    assert {image["file"]: (image["times"], image["learning"]) for image in found["images"]} == {
        first: (2, True), second: (2, True), third: (0, False),
    }
    assert all(image["media_ref"] for image in found["images"])


def test_before_the_first_step_no_image_is_being_learned(site, world):  # noqa: F811
    found = data(live(site, world))

    assert found["step"] is None
    assert [image["learning"] for image in found["images"]] == [False] * len(world.images)


def test_another_user_cannot_read_the_live_view_nor_the_film_of_a_run(site, world):  # noqa: F811
    refused(live(site, world, OTHER), 404, "run_not_found")
    refused(site(OTHER).get(f"{RUNS}/{world.run['id']}/film"), 404, "run_not_found")


def test_the_likeness_curve_gives_each_complete_round_of_samples_its_score_once(site, world, faces):  # noqa: F811
    (world.folder / sample_path(100, 0)).unlink()

    assert live_scores.update(world.run["id"])
    assert [(point["step"], point["score"]) for point in live_scores.curve(world.run["id"])] == [(0, pytest.approx(0.0)), (200, pytest.approx(1.0))]

    Image.new("RGB", (8, 8)).save(world.folder / sample_path(100, 0))
    faces.detected.clear()
    assert live_scores.update(world.run["id"])
    assert [(point["step"], point["score"]) for point in data(live(site, world))["scores"]] == [
        (0, pytest.approx(0.0)), (100, pytest.approx(0.6)), (200, pytest.approx(1.0)),
    ]
    assert sample_name(200, 0) not in sum(faces.detected, [])
    assert not live_scores.update(world.run["id"])


def test_the_scores_are_computed_when_the_training_goes_on_after_the_samples_and_the_page_is_told(world, monkeypatch):
    told = []
    monkeypatch.setattr(live_scores.threading, "Thread", Now)
    monkeypatch.setattr(monitor, "SUBSCRIBERS", [])
    live_scores.start()
    live_scores.start()
    monitor.subscribe(lambda run, event: event is None and told.append(run["id"]))

    monitor.publish(world.run, {"type": protocol.PHASE, "phase": protocol.SAMPLING})
    assert live_scores.curve(world.run["id"]) == []

    monitor.publish(world.run, TRAINING)
    assert len(live_scores.curve(world.run["id"])) == 3
    monitor.publish(world.run, {"type": protocol.FINISHED, "status": "done"})
    assert told == [world.run["id"]]

    live_scores.stop()
    assert live_scores.on_event not in monitor.SUBSCRIBERS


@pytest.mark.parametrize("model", [{"available": False}, {"available": True, "device": "cuda"}])
def test_the_likeness_waits_for_the_end_when_its_model_is_missing_or_runs_on_the_graphics_card(site, finished, faces, monkeypatch, model):  # noqa: F811
    from src.plugin_api import media

    world = finished(recipe="style")
    monkeypatch.setattr(media, "image_embedder", lambda: {"model": "fake", **model})
    monkeypatch.setattr(media, "embed_images", lambda images: pytest.fail("no image may be embedded"))

    assert not live_scores.update(world.run["id"])
    assert data(live(site, world))["scored"] is False


def test_the_film_shows_every_step_of_one_sample_and_is_kept_until_a_sample_changes(site, world):  # noqa: F811
    from src.plugin_api import media

    response = site().get(f"{RUNS}/{world.run['id']}/film", params={"sample": 1})

    assert (response.status_code, response.headers["content-type"]) == (200, "video/mp4")
    [made] = (world.folder / film.FILMS_DIR).iterdir()
    assert made.read_bytes() == response.content
    probe = media.probe_video(made)
    if probe is not None:
        assert probe.duration == pytest.approx(2 * (film.HOLD_SECONDS + film.FADE_SECONDS) + film.LAST_SECONDS, abs=0.2)

    stamp = made.stat().st_mtime_ns
    site().get(f"{RUNS}/{world.run['id']}/film", params={"sample": 1})
    assert made.stat().st_mtime_ns == stamp
    Image.new("RGB", (8, 8), (200, 0, 0)).save(world.folder / sample_path(200, 1))
    site().get(f"{RUNS}/{world.run['id']}/film", params={"sample": 1})
    [again] = (world.folder / film.FILMS_DIR).iterdir()
    assert again.name != made.name


def test_a_long_film_stays_under_its_longest_length(tmp_path):
    paths = [tmp_path / f"{number}.png" for number in range(60)]
    for path in paths:
        Image.new("RGB", (32, 48)).save(path)

    frames = list(film._frames([(number * 10, path) for number, path in enumerate(paths)]))

    assert len(frames) / film.FPS <= film.LONGEST_SECONDS + film.LAST_SECONDS
    assert {frame.size for frame in frames} == {(32, 48)}


def test_a_film_needs_a_finished_run_two_steps_and_a_known_sample(site, finished, faces, trainers):  # noqa: F811
    short = finished(steps=(100,))

    refused(site().get(f"{RUNS}/{short.run['id']}/film"), 409, "film_too_short")
    refused(site().get(f"{RUNS}/{short.run['id']}/film", params={"sample": 99}), 404, "sample_not_found")
    refused(site().get(f"{RUNS}/{at(runs.TRAINING)['id']}/film"), 409, "run_not_finished")


def test_without_a_video_encoder_the_film_is_refused_and_leaves_no_file(site, world, monkeypatch):  # noqa: F811
    from src.plugin_api import media

    def absent(*_):
        raise media.FFmpegNotFoundError("none")

    monkeypatch.setattr(media, "StreamingMp4Writer", absent)

    refused(site().get(f"{RUNS}/{world.run['id']}/film"), 409, "film_no_encoder")
    assert list((world.folder / film.FILMS_DIR).iterdir()) == []
