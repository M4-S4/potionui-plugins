import asyncio
import math

import pytest
from backend import judge, live_scores, paths, runs
from PIL import Image

from .dataset_support import OWNER, make_user
from .result_support import faces, finished, sample_name, sample_path  # noqa: F401
from .test_captions import NO_LLM, Writer, tmp_files
from .test_routes_results import data, scores, steps_of, url
from .test_routes_runs import published, site, stops  # noqa: F401
from .weight_support import catalogue  # noqa: F401


@pytest.fixture
def seer(tmp_path, monkeypatch):
    from src.plugin_api import prompts

    monkeypatch.setattr(paths, "storage_dir", lambda: tmp_path)
    stand_in = Writer(tmp_path)
    monkeypatch.setattr(prompts, "prompt_writer_status", stand_in.writer_status)
    monkeypatch.setattr(prompts, "write_prompt_for_preset", stand_in.write)
    return stand_in


@pytest.fixture
def posed(finished, faces, seer):  # noqa: F811
    world = finished(recipe="pose", images=5)
    seer.outcomes = {number: "Yes." for number in range(1, 50)}
    return world


def refusal(code):
    from src.plugin_api.prompts import PromptWriteRefused

    return PromptWriteRefused(code, "The model said no.")


@pytest.mark.parametrize("reply, found", [
    ("yes", 1.0), ("No.", 0.0), ("**Yes**, the arms match", 1.0), ("The answer is no", 0.0), ("yes and no", None), ("I cannot tell", None), ("nothing known", None), ("", None),
])
def test_only_a_plain_yes_or_no_is_a_verdict(reply, found):
    assert judge.verdict(reply) == found


def test_the_score_of_a_pose_is_the_share_of_samples_where_the_model_sees_it(site, posed, seer):  # noqa: F811
    seer.outcomes[1] = "no"

    result = data(site().post(url(posed, "scores")))

    expected = (posed.prompts - 1) / posed.prompts
    assert scores(result) == {100: pytest.approx(expected), 200: 1.0}
    assert (result["likeness"], result["identity_available"], result["score_problem"]) == ("judge", True, "")
    assert all(0 < checkpoint["identity_margin"] < 1 for checkpoint in steps_of(result))
    assert len(seer.calls) == 2 * posed.prompts


def test_the_model_is_shown_three_images_of_the_dataset_then_the_sample_and_the_copies_are_deleted(site, posed, seer, tmp_path):  # noqa: F811
    seen = []
    seer.hooks[1] = lambda: seen.extend(Image.open(path).convert("RGB").getpixel((0, 0))[0] for path in seer.calls[0]["files"])
    Image.new("RGB", (3000, 1500)).save(posed.folder / sample_path(100, 1))
    sizes = []
    seer.hooks[2] = lambda: sizes.append(Image.open(seer.calls[1]["files"][-1]).size)

    data(site().post(url(posed, "scores")))

    assert [round(value / 40) for value in seen[:3]] == [0, 2, 4] and len(seen) == 4
    assert sizes == [(1024, 512)]
    assert "woman" in seer.calls[0]["instruction"]
    assert tmp_files(tmp_path) == []


def test_a_sample_the_model_cannot_answer_for_is_left_out_of_the_score(site, posed, seer):  # noqa: F811
    seer.outcomes.update({1: refusal("media_unreadable"), 2: "maybe"})

    result = data(site().post(url(posed, "scores")))

    assert scores(result)[100] == (1.0 if posed.prompts > 2 else None)
    assert result["identity_available"] is True


def test_a_refusal_of_the_model_keeps_the_answers_already_given_and_the_next_call_goes_on(site, posed, seer):  # noqa: F811
    seer.outcomes[posed.prompts + 1] = refusal("llm_unavailable")

    first = data(site().post(url(posed, "scores")))
    calls = len(seer.calls)
    second = data(site().post(url(posed, "scores")))

    assert (first["identity_available"], first["score_problem"]) == (False, "The model said no.")
    assert scores(first) == {100: 1.0, 200: None}
    assert scores(second) == {100: 1.0, 200: 1.0}
    assert len(seer.calls) - calls == posed.prompts


def test_without_a_model_that_sees_images_no_score_is_given_and_the_page_is_told_why(site, posed, seer):  # noqa: F811
    seer.status = NO_LLM

    result = data(site().post(url(posed, "scores")))

    assert (result["identity_available"], result["score_problem"]) == (False, NO_LLM["message"])
    assert set(scores(result).values()) == {None}
    assert seer.calls == []


async def test_two_calls_at_once_ask_about_each_sample_once(posed, seer):
    owner = make_user(OWNER)

    await asyncio.gather(*(judge.score(owner, posed.run) for _ in range(2)))

    assert len(seer.calls) == 2 * posed.prompts


def test_only_the_new_images_of_a_refined_checkpoint_are_judged(site, posed, seer):  # noqa: F811
    data(site().post(url(posed, "scores")))
    calls = len(seer.calls)
    Image.new("RGB", (8, 8)).save(posed.folder / "samples" / sample_name(200, posed.prompts))
    seer.outcomes[calls + 1] = "no"
    runs.unscore(posed.checkpoints[200]["id"])

    result = data(site().post(url(posed, "scores")))

    assert len(seer.calls) == calls + 1
    assert scores(result)[200] == pytest.approx(posed.prompts / (posed.prompts + 1))


def test_a_pose_is_not_followed_during_the_training(posed):
    assert live_scores.available(posed.run) is False


def test_the_margin_of_a_share_stays_wide_when_every_answer_is_the_same():
    from backend import identity

    assert identity.share_margin([1.0] * 4) == pytest.approx(1.96 * math.sqrt(0.75 * 0.25 / 8))
    assert identity.share_margin([1.0] * 40) < identity.share_margin([1.0] * 4)
    assert identity.share_margin([None]) is None
