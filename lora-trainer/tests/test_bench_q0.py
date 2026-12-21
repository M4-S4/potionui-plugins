import json

import pytest

from .manual import bench_q0


def vectors_file(path, vectors):
    path.write_text(json.dumps({"images": [{"file": f"{index}.png", "vector": vector, "faces": int(vector is not None)} for index, vector in enumerate(vectors)]}))
    return path


def test_the_plan_gives_each_prompt_its_line_number_as_seed_and_drops_the_trigger_word_for_the_leak_set(tmp_path):
    result = bench_q0.plan(["zxq woman, smiling", "portrait of zxq woman"], ["a tall man, smiling"], "zxq")
    assert result["identity"] == [{"prompt": "zxq woman, smiling", "seed": 1}, {"prompt": "portrait of zxq woman", "seed": 2}]
    assert result["leak"] == [{"prompt": "woman, smiling", "seed": 1}, {"prompt": "portrait of woman", "seed": 2}]
    assert result["other"] == [{"prompt": "a tall man, smiling", "seed": 1}]


def test_a_plan_with_an_identity_prompt_without_the_trigger_word_is_refused():
    with pytest.raises(ValueError):
        bench_q0.plan(["a woman, smiling"], [], "zxq")


def test_the_measure_scores_each_set_against_the_reference_and_skips_images_without_a_face(tmp_path):
    reference = vectors_file(tmp_path / "ref.json", [[1.0, 0.0], [1.0, 0.0]])
    identity = vectors_file(tmp_path / "id.json", [[1.0, 0.0], [0.0, 1.0], None])
    leak = vectors_file(tmp_path / "leak.json", [[0.0, 1.0], [0.0, 2.0]])
    result = bench_q0.measure(reference, {"identity": identity, "leak": leak}, None, 4.8)
    assert result["identity"] == {"mean": 0.5, "std": pytest.approx(0.7071, abs=1e-4), "count": 2, "images": 3}
    assert result["leak"]["mean"] == 0.0
    assert result["seconds_per_step"] == 4.8
    assert "diversity" not in result


def test_diversity_is_the_mean_cosine_distance_between_every_pair_of_images(tmp_path):
    reference = vectors_file(tmp_path / "ref.json", [[1.0, 0.0]])
    identity = vectors_file(tmp_path / "id.json", [[1.0, 0.0]])
    images = vectors_file(tmp_path / "images.json", [[1.0, 0.0], [0.0, 3.0], [1.0, 0.0], None])
    result = bench_q0.measure(reference, {"identity": identity}, images, None)
    assert result["diversity"]["mean"] == pytest.approx(2 / 3)
    assert result["diversity"]["count"] == 3


REFERENCE = {
    "identity": {"mean": 0.65, "std": 0.04}, "leak": {"mean": 0.30, "std": 0.05}, "diversity": {"mean": 0.40, "std": 0.02},
    "seconds_per_step": 5.0,
}


@pytest.mark.parametrize(("candidate", "default", "failed"), [
    ({"identity": {"mean": 0.62}, "leak": {"mean": 0.19}, "seconds_per_step": 5.5}, True, None),
    ({"identity": {"mean": 0.60}, "leak": {"mean": 0.19}, "seconds_per_step": 5.5}, False, "identity_kept"),
    ({"identity": {"mean": 0.65}, "leak": {"mean": 0.21}, "seconds_per_step": 5.5}, False, "target_better"),
    ({"identity": {"mean": 0.65}, "leak": {"mean": 0.19}, "seconds_per_step": 6.5}, False, "cost_ok"),
])
def test_an_idea_becomes_a_default_only_if_identity_holds_the_target_gains_two_sigmas_and_the_cost_stays_under_a_fifth(candidate, default, failed):
    result = bench_q0.decide(REFERENCE, candidate, "leak")
    assert result["default"] is default
    if failed:
        assert result[failed] is False


def test_a_target_that_should_rise_counts_a_rise_as_a_gain():
    candidate = {"identity": {"mean": 0.65}, "diversity": {"mean": 0.45}, "seconds_per_step": 5.0}
    assert bench_q0.decide(REFERENCE, candidate, "diversity")["default"] is True
    candidate["diversity"]["mean"] = 0.35
    assert bench_q0.decide(REFERENCE, candidate, "diversity")["default"] is False


def test_the_command_line_writes_the_plan_and_exits_unusable_on_a_missing_file(tmp_path, capsys):
    prompts = tmp_path / "prompts.txt"
    prompts.write_text("zxq woman, smiling\n\nzxq woman, outdoors\n", encoding="utf-8")
    others = tmp_path / "others.txt"
    others.write_text("a tall man\n", encoding="utf-8")
    out = tmp_path / "plan.json"
    assert bench_q0.main(["plan", "--prompts", str(prompts), "--others", str(others), "--trigger", "zxq", "--out", str(out)]) == 0
    assert len(json.loads(out.read_text(encoding="utf-8"))["leak"]) == 2
    assert bench_q0.main(["plan", "--prompts", str(tmp_path / "none.txt"), "--others", str(others), "--trigger", "zxq", "--out", str(out)]) == 2
    assert "unusable input" in capsys.readouterr().err
