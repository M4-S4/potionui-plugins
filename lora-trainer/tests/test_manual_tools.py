import json
import os
import shlex
import statistics
import sys
import types
from pathlib import Path

import pytest
import yaml
import torch
from PIL import Image
from safetensors.torch import save_file

from .manual import compare_public_keys, identity_score, sample_grid, scratch_run, vram_log

RED = (255, 0, 0)
BLUE = (0, 0, 255)
WHITE = (255, 255, 255)
SAMPLER_LINE = "2026/12/17 02:00:01.123, 5321, 12282"
STEADY_SAMPLER = "import time\nwhile True:\n print('2026/12/17 02:00:01.000, 100, 1000', flush=True)\n time.sleep(0.02)"
BRIEF_SAMPLES = 3
BRIEF_SAMPLER = f"import time\nfor _ in range({BRIEF_SAMPLES}):\n print('2026/12/17 02:00:01.000, 100, 1000', flush=True)\ntime.sleep(30)"


def python(code):
    return [sys.executable, "-c", code]


def solid(path, color, size=(4, 4)):
    Image.new("RGB", size, color).save(path)
    return path


def colours(image):
    return {color: amount for amount, color in image.getcolors(image.size[0] * image.size[1])}


def count(image, color):
    return colours(image).get(color, 0)


def vectors_file(path, entries, faces=None):
    counts = faces or [int(vector is not None) for vector in entries]
    path.write_text(json.dumps({"images": [{"file": f"{index}.png", "vector": vector, "faces": count} for index, (vector, count) in enumerate(zip(entries, counts))]}))
    return path


def run_main(module, argv, capsys):
    code = module.main(argv)
    return code, capsys.readouterr()


def test_the_centroid_is_the_normalised_mean_of_the_vectors():
    assert identity_score.centroid([[2.0, 0.0], [0.0, 2.0]]) == pytest.approx([2**-0.5, 2**-0.5])


@pytest.mark.parametrize("vectors", [[], [[1.0, 0.0], [1.0]], [[1.0, 0.0], [-1.0, 0.0]]])
def test_a_centroid_of_nothing_or_of_unequal_or_cancelling_vectors_is_refused(vectors):
    with pytest.raises(ValueError):
        identity_score.centroid(vectors)


def test_scores_are_cosines_of_vectors_that_need_not_be_normalised():
    result = identity_score.scores([[3.0, 0.0], [0.0, 5.0], [-2.0, 0.0]], [1.0, 0.0])
    assert result == pytest.approx([1.0, 0.0, -1.0])


def test_a_zero_vector_cannot_be_scored():
    with pytest.raises(ValueError):
        identity_score.scores([[0.0, 0.0]], [1.0, 0.0])


def test_a_gain_above_the_noise_of_the_baseline_passes_the_verdict():
    without = [0.10, 0.12, 0.11, 0.09]
    result = identity_score.verdict([0.5] * 4, without, 5, 6, minimum_faces=4)
    assert result["mean_with"] == pytest.approx(0.5)
    assert result["mean_without"] == pytest.approx(0.105)
    assert result["std_without"] == pytest.approx(statistics.stdev(without))
    assert result["gain"] == pytest.approx(0.395)
    assert result["threshold"] == pytest.approx(3 * statistics.stdev(without))
    assert (result["faces_with"], result["faces_without"], result["images_with"], result["images_without"]) == (4, 4, 5, 6)
    assert result["enough_faces"] is True
    assert result["passed"] is True


def test_a_gain_inside_the_noise_of_the_baseline_does_not_pass():
    result = identity_score.verdict([0.12] * 4, [0.0, 0.2, 0.1, 0.1], 4, 4, minimum_faces=4)
    assert result["passed"] is False
    assert result["enough_faces"] is True


def test_the_sigma_factor_scales_the_threshold():
    without = [0.0, 0.2, 0.1, 0.1]
    assert identity_score.verdict([0.3] * 4, without, 4, 4, sigmas=1.0, minimum_faces=4)["passed"] is True
    assert identity_score.verdict([0.3] * 4, without, 4, 4, sigmas=3.0, minimum_faces=4)["passed"] is False


def test_too_few_faces_fail_even_with_a_large_gain():
    result = identity_score.verdict([0.9] * 11, [0.1, 0.2] * 6, 12, 12)
    assert result["enough_faces"] is False
    assert result["passed"] is False


def test_fewer_than_two_scores_leave_the_statistics_empty_and_the_verdict_failed():
    result = identity_score.verdict([0.9, 0.8], [0.1], 2, 3, minimum_faces=1)
    assert result["std_without"] is None
    assert result["threshold"] is None
    assert result["gain"] is None
    assert result["passed"] is False
    empty = identity_score.verdict([], [], 0, 0, minimum_faces=0)
    assert empty["mean_with"] is None
    assert empty["passed"] is False


def test_collect_keeps_the_vector_of_the_best_face_of_each_image_sorted_by_name(tmp_path):
    for name in ("b.png", "a.jpg", "c.webp", "d.jpeg", "notes.txt"):
        (tmp_path / name).write_bytes(b"")
    faces = {"a.jpg": [{"landmarks": "A1"}, {"landmarks": "A2"}], "b.png": [], "c.webp": [{"landmarks": "C1"}], "d.jpeg": [{"landmarks": "D1"}]}
    embedded = []

    def detect(paths, min_score=0.5):
        return [faces[Path(path).name] for path in paths]

    def embed(pairs):
        embedded.extend((Path(path).name, landmarks) for path, landmarks in pairs)
        return [[float(len(embedded)), 0.0] for _ in pairs]

    result = identity_score.collect(tmp_path, detect, embed)
    assert [entry["file"] for entry in result["images"]] == ["a.jpg", "b.png", "c.webp", "d.jpeg"]
    assert [entry["vector"] for entry in result["images"]] == [[3.0, 0.0], None, [3.0, 0.0], [3.0, 0.0]]
    assert embedded == [("a.jpg", "A1"), ("c.webp", "C1"), ("d.jpeg", "D1")]
    assert [entry["faces"] for entry in result["images"]] == [len(faces[name]) for name in ("a.jpg", "b.png", "c.webp", "d.jpeg")]


def test_collect_does_not_embed_when_no_face_is_found(tmp_path):
    (tmp_path / "a.png").write_bytes(b"")

    def embed(pairs):
        raise AssertionError("embed must not be called")

    assert identity_score.collect(tmp_path, lambda paths, min_score=0.5: [[]], embed) == {"images": [{"file": "a.png", "vector": None, "faces": 0}]}


def score_arguments(tmp_path, with_vectors, without_vectors, *extra):
    reference = vectors_file(tmp_path / "ref.json", [[1.0, 0.0], [1.0, 0.1], None])
    return ["score", "--reference", str(reference), "--with", str(vectors_file(tmp_path / "with.json", with_vectors)), "--without", str(vectors_file(tmp_path / "without.json", without_vectors)), *extra]


def test_the_score_command_exits_zero_and_prints_the_verdict_when_the_run_passed(tmp_path, capsys):
    arguments = score_arguments(tmp_path, [[1.0, 0.0]] * 3 + [None], [[0.0, 1.0], [0.1, 1.0], [0.0, 1.0]], "--minimum-faces", "3")
    code, output = run_main(identity_score, arguments, capsys)
    printed = json.loads(output.out)
    assert code == 0
    assert printed["passed"] is True
    assert printed["faces_reference"] == 2
    assert (printed["images_with"], printed["faces_with"]) == (4, 3)


def test_the_score_command_exits_one_when_the_run_did_not_pass(tmp_path, capsys):
    code, output = run_main(identity_score, score_arguments(tmp_path, [[0.0, 1.0]] * 3, [[0.0, 1.0], [0.1, 1.0], [0.0, 1.0]], "--minimum-faces", "3"), capsys)
    assert code == 1
    assert json.loads(output.out)["passed"] is False


def test_the_score_command_reports_unusable_input_on_standard_error_with_exit_two(tmp_path, capsys):
    arguments = score_arguments(tmp_path, [[1.0, 0.0]], [[1.0, 0.0]])
    arguments[2] = str(tmp_path / "missing.json")
    code, output = run_main(identity_score, arguments, capsys)
    assert code == 2
    assert output.out == ""
    assert output.err.strip()
    arguments = score_arguments(tmp_path, [[1.0, 0.0]], [[1.0, 0.0]])
    vectors_file(tmp_path / "ref.json", [None])
    code, output = run_main(identity_score, arguments, capsys)
    assert code == 2
    assert output.err.strip()


def test_the_vectors_command_writes_the_collected_file_through_the_host_functions(tmp_path, monkeypatch, capsys):
    (tmp_path / "images").mkdir()
    (tmp_path / "images" / "a.png").write_bytes(b"")
    media = types.ModuleType("src.plugin_api.media")
    media.detect_faces = lambda paths, min_score=0.5: [[{"landmarks": [[0, 0]] * 5}] for _ in paths]
    media.embed_faces = lambda pairs: [[1.0, 0.0] for _ in pairs]
    for name in ("src", "src.plugin_api"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setitem(sys.modules, "src.plugin_api.media", media)
    out = tmp_path / "vectors.json"
    code, output = run_main(identity_score, ["vectors", "--images", str(tmp_path / "images"), "--out", str(out)], capsys)
    assert code == 0
    assert json.loads(out.read_text()) == {"images": [{"file": "a.png", "vector": [1.0, 0.0], "faces": 1}]}
    assert json.loads(output.out)["out"] == str(out)


def coherence(tmp_path, capsys, entries, *extra, faces=None):
    code, output = run_main(identity_score, ["coherence", "--vectors", str(vectors_file(tmp_path / "set.json", entries, faces)), *extra], capsys)
    return code, output


def test_coherence_keeps_the_images_with_one_face_close_to_the_centroid_of_the_set(tmp_path, capsys):
    entries = [[1.0, 0.0], [2.0, 0.2], [1.0, -0.1], [0.0, 1.0], None, [1.0, 0.05]]
    code, output = coherence(tmp_path, capsys, entries, "--minimum-kept", "3", faces=[1, 1, 1, 1, 0, 2])
    result = json.loads(output.out)
    reference = identity_score.centroid([vector for vector in entries if vector is not None])
    expected = identity_score.scores([vector for vector in entries if vector is not None], reference)
    assert code == 0
    assert [image["file"] for image in result["images"]] == [f"{index}.png" for index in range(6)]
    assert [image["cosine"] for image in result["images"]] == pytest.approx([*expected[:4], None, expected[4]])
    assert [image["kept"] for image in result["images"]] == [True, True, True, False, False, False]
    assert [image["faces"] for image in result["images"]] == [1, 1, 1, 1, 0, 2]
    assert (result["kept"], result["images_total"], result["enough"]) == (3, 6, True)
    assert all(image["master_cosine"] is None for image in result["images"])


def test_coherence_fails_when_too_few_images_are_kept_and_the_default_floor_is_fifteen(tmp_path, capsys):
    fourteen, fifteen = [[1.0, 0.01 * index] for index in range(14)], [[1.0, 0.01 * index] for index in range(15)]
    code_low, output_low = coherence(tmp_path, capsys, fourteen)
    code_enough, output_enough = coherence(tmp_path, capsys, fifteen)
    assert (code_low, json.loads(output_low.out)["enough"]) == (1, False)
    assert (code_enough, json.loads(output_enough.out)["enough"]) == (0, True)


def test_coherence_counts_an_image_exactly_at_the_cosine_floor_and_takes_another_floor(tmp_path, capsys):
    entries = [[1.0, 0.0], [1.0, 0.0], [0.0, 1.0]]
    reference = identity_score.centroid(entries)
    low = identity_score.scores(entries, reference)[2]
    code_at, output_at = coherence(tmp_path, capsys, entries, "--minimum-cosine", repr(low), "--minimum-kept", "3")
    code_above, output_above = coherence(tmp_path, capsys, entries, "--minimum-cosine", repr(low + 1e-6), "--minimum-kept", "3")
    assert (code_at, json.loads(output_at.out)["kept"]) == (0, 3)
    assert (code_above, json.loads(output_above.out)["kept"]) == (1, 2)


def test_coherence_reports_the_cosine_to_the_master_image_without_letting_it_decide(tmp_path, capsys):
    master = vectors_file(tmp_path / "master.json", [[0.0, 1.0]])
    entries = [[1.0, 0.0], [1.0, 0.0], [1.0, 1.0]]
    code, output = coherence(tmp_path, capsys, entries, "--master", str(master), "--minimum-kept", "3")
    result = json.loads(output.out)
    assert code == 0
    assert [image["master_cosine"] for image in result["images"]] == pytest.approx([0.0, 0.0, 2 ** -0.5])
    assert [image["kept"] for image in result["images"]] == [True, True, True]


@pytest.mark.parametrize("entries", [[], [None, None]])
def test_coherence_without_any_face_is_unusable(tmp_path, capsys, entries):
    code, output = coherence(tmp_path, capsys, entries)
    assert code == 2
    assert output.err.strip()


def test_coherence_with_a_master_file_that_holds_no_face_is_unusable(tmp_path, capsys):
    master = vectors_file(tmp_path / "master.json", [None])
    code, output = coherence(tmp_path, capsys, [[1.0, 0.0]], "--master", str(master))
    assert code == 2
    assert output.err.strip()


def core_face_modules(monkeypatch, calls):
    boxes = types.ModuleType("src.platform.util.face_boxes")
    identity = types.ModuleType("src.platform.util.face_identity")

    def detect(model, images, min_score=0.5):
        calls.append(("detect", model, list(images)))
        return [[{"landmarks": [[0, 0]] * 5}] if Path(image).stem != "empty" else [] for image in images]

    def embed(models, model, faces):
        models.begin_generation(None)
        models.begin_lease("lease")
        try:
            session = models.acquire("key", "fingerprint", lambda: [2.0, 0.0], estimated_vram_gb=0.25)
            calls.append(("embed", model, [image for image, _ in faces]))
            return [session for _ in faces]
        finally:
            models.end_lease("lease")

    boxes.detect, identity.embed = detect, embed
    util = types.ModuleType("src.platform.util")
    util.face_boxes, util.face_identity = boxes, identity
    for name in ("src", "src.platform"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    for module in (util, boxes, identity):
        monkeypatch.setitem(sys.modules, module.__name__, module)


def face_model_files(tmp_path):
    detector, embedder = tmp_path / "detector.onnx", tmp_path / "embedder.onnx"
    detector.write_bytes(b"d")
    embedder.write_bytes(b"e")
    return detector, embedder


def test_the_vectors_command_given_both_model_files_reads_faces_without_the_running_host(tmp_path, monkeypatch, capsys):
    images = tmp_path / "images"
    images.mkdir()
    for name in ("a.png", "empty.png"):
        (images / name).write_bytes(b"")
    detector, embedder = face_model_files(tmp_path)
    calls = []
    core_face_modules(monkeypatch, calls)
    monkeypatch.delitem(sys.modules, "src.plugin_api.media", raising=False)
    out = tmp_path / "vectors.json"
    code, output = run_main(identity_score, ["vectors", "--images", str(images), "--out", str(out), "--detector", str(detector), "--embedder", str(embedder)], capsys)
    assert code == 0
    assert json.loads(out.read_text()) == {"images": [{"file": "a.png", "vector": [2.0, 0.0], "faces": 1}, {"file": "empty.png", "vector": None, "faces": 0}]}
    assert calls == [("detect", detector, [str(images / "a.png"), str(images / "empty.png")]), ("embed", embedder, [str(images / "a.png")])]
    assert json.loads(output.out)["faces"] == 1


@pytest.mark.parametrize("given", ["--detector", "--embedder"])
def test_the_vectors_command_refuses_one_model_file_without_the_other(tmp_path, monkeypatch, capsys, given):
    (tmp_path / "images").mkdir()
    detector, _ = face_model_files(tmp_path)
    core_face_modules(monkeypatch, [])
    out = tmp_path / "vectors.json"
    code, output = run_main(identity_score, ["vectors", "--images", str(tmp_path / "images"), "--out", str(out), given, str(detector)], capsys)
    assert code == 2
    assert "--detector" in output.err and "--embedder" in output.err
    assert not out.exists()


@pytest.mark.parametrize("missing", ["--detector", "--embedder"])
def test_the_vectors_command_refuses_a_model_file_that_does_not_exist(tmp_path, monkeypatch, capsys, missing):
    (tmp_path / "images").mkdir()
    (tmp_path / "images" / "a.png").write_bytes(b"")
    paths = dict(zip(("--detector", "--embedder"), face_model_files(tmp_path)))
    paths[missing] = tmp_path / "absent.onnx"
    calls = []
    core_face_modules(monkeypatch, calls)
    out = tmp_path / "vectors.json"
    code, output = run_main(identity_score, ["vectors", "--images", str(tmp_path / "images"), "--out", str(out), *(str(part) for pair in paths.items() for part in pair)], capsys)
    assert code == 2
    assert "absent.onnx" in output.err
    assert calls == [] and not out.exists()


def test_the_grid_lays_the_images_out_on_white_with_a_label_strip(tmp_path):
    red, blue = solid(tmp_path / "r.png", RED), solid(tmp_path / "b.png", BLUE, (8, 8))
    image = sample_grid.grid([[red, blue], [None, red]], ["one", "two"], ["left", "right"])
    assert image.mode == "RGB"
    assert count(image, RED) == 2 * 16
    assert count(image, BLUE) == 16
    assert image.size[0] > 2 * 8 and image.size[1] > 2 * 8
    assert count(image, WHITE) > 16
    assert set(colours(image)) - {WHITE, RED, BLUE}


def test_a_given_cell_size_overrides_the_size_of_the_first_image(tmp_path):
    red = solid(tmp_path / "r.png", RED)
    image = sample_grid.grid([[red]], ["x"], ["y"], cell=(10, 6))
    assert count(image, RED) == 60


def test_the_grid_grows_with_the_number_of_rows_and_columns_by_the_cell_size(tmp_path):
    red = solid(tmp_path / "r.png", RED)
    one = sample_grid.grid([[red]], ["x"], ["y"])
    two = sample_grid.grid([[red, red], [red, red]], ["x", "x"], ["y", "y"])
    assert (two.size[0] - one.size[0], two.size[1] - one.size[1]) == (4, 4)


def test_rows_of_unequal_length_are_refused(tmp_path):
    red = solid(tmp_path / "r.png", RED)
    with pytest.raises(ValueError):
        sample_grid.grid([[red, red], [red]], ["a", "b"], ["c", "d"])


def test_a_grid_without_any_image_and_without_a_cell_size_is_refused():
    with pytest.raises(ValueError):
        sample_grid.grid([[None]], ["a"], ["b"])


def test_the_run_layout_has_one_row_per_prompt_and_one_column_per_step(tmp_path):
    samples = tmp_path / "samples"
    samples.mkdir()
    for name in ("step-00000250-0.png", "step-00000000-0.png", "step-00000000-1.png", "step-00000010-1.png"):
        (samples / name).write_bytes(b"")
    rows, row_labels, column_labels = sample_grid.run_layout(tmp_path)
    assert row_labels == ["prompt 0", "prompt 1"]
    assert column_labels == ["step 0", "step 10", "step 250"]
    assert rows == [[samples / "step-00000000-0.png", None, samples / "step-00000250-0.png"], [samples / "step-00000000-1.png", samples / "step-00000010-1.png", None]]


def test_the_pair_layout_matches_files_by_name_and_leaves_one_sided_files_empty(tmp_path):
    without, with_lora = tmp_path / "without", tmp_path / "with"
    without.mkdir()
    with_lora.mkdir()
    for name in ("b.png", "a.png"):
        (without / name).write_bytes(b"")
    for name in ("b.png", "c.png"):
        (with_lora / name).write_bytes(b"")
    rows, row_labels, column_labels = sample_grid.pair_layout(without, with_lora)
    assert row_labels == ["a.png", "b.png", "c.png"]
    assert column_labels == ["without", "with"]
    assert rows == [[without / "a.png", None], [without / "b.png", with_lora / "b.png"], [None, with_lora / "c.png"]]


def test_the_run_command_writes_the_sheet_and_prints_its_shape(tmp_path, capsys):
    samples = tmp_path / "run" / "samples"
    samples.mkdir(parents=True)
    for name in ("step-00000000-0.png", "step-00000005-0.png", "step-00000000-1.png"):
        solid(samples / name, RED)
    out = tmp_path / "sheet.png"
    code, output = run_main(sample_grid, ["run", "--run-dir", str(tmp_path / "run"), "--out", str(out)], capsys)
    printed = json.loads(output.out)
    with Image.open(out) as sheet:
        assert list(sheet.size) == printed["size"]
    assert (code, printed["rows"], printed["columns"], printed["out"]) == (0, 2, 2, str(out))


def test_the_pairs_command_writes_the_sheet_and_prints_its_shape(tmp_path, capsys):
    for side in ("without", "with"):
        (tmp_path / side).mkdir()
        solid(tmp_path / side / "a.png", RED)
    out = tmp_path / "sheet.png"
    code, output = run_main(sample_grid, ["pairs", "--without", str(tmp_path / "without"), "--with", str(tmp_path / "with"), "--out", str(out)], capsys)
    printed = json.loads(output.out)
    assert (code, printed["rows"], printed["columns"]) == (0, 1, 2)
    assert out.is_file()


def test_a_sampler_line_is_parsed_into_timestamp_and_memory_figures():
    assert vram_log.parse(SAMPLER_LINE + "\n") == ("2026/12/17 02:00:01.123", 5321, 12282)


@pytest.mark.parametrize("line", ["", "   \n", "timestamp, memory.used [MiB], memory.total [MiB]", "garbage", "a, b, c", "2026/12/17 02:00:01.123, 5321"])
def test_a_line_that_is_not_a_sample_is_ignored(line):
    assert vram_log.parse(line) is None


def test_the_summary_reports_the_first_peak_and_the_headroom_in_gigabytes():
    samples = [("t1", 1024, 12288), ("t2", 4096, 12288), ("t3", 4096, 12288), ("t4", 2048, 12288)]
    assert vram_log.summary(samples) == {"samples": 4, "first_mib": 1024, "peak_mib": 4096, "last_mib": 2048, "total_mib": 12288, "peak_at": "t2", "peak_gb": 4.0, "headroom_gb": 8.0}


def test_the_summary_rounds_gigabytes_to_three_decimals():
    result = vram_log.summary([("t", 1000, 3000)])
    assert (result["peak_gb"], result["headroom_gb"]) == (0.977, 1.953)


def test_the_summary_of_no_samples_counts_zero_and_has_no_figures():
    result = vram_log.summary([])
    assert result["samples"] == 0
    assert all(value is None for key, value in result.items() if key != "samples")


def test_follow_records_the_resting_memory_before_the_command_and_the_load_during_it(tmp_path):
    marker = tmp_path / "started"
    sampler = python(f"import os, time\nwhile True:\n print('2026/12/17 02:00:01.000, ' + ('900' if os.path.exists({str(marker)!r}) else '100') + ', 1000', flush=True)\n time.sleep(0.02)")
    command = python(f"import time, pathlib\npathlib.Path({str(marker)!r}).write_text('x')\ntime.sleep(0.3)")
    code, samples = vram_log.follow(sampler, command, tmp_path / "log.csv", settle_seconds=0.1)
    assert code == 0
    assert samples[0][1] == 100
    assert max(used for _, used, _ in samples) == 900
    assert samples[-1][1] == 900


def test_follow_writes_every_sample_to_a_csv_with_a_header(tmp_path):
    code, samples = vram_log.follow(python(STEADY_SAMPLER), python("import time; time.sleep(0.2)"), tmp_path / "log.csv", settle_seconds=0.05)
    lines = (tmp_path / "log.csv").read_text().splitlines()
    assert lines[0] == "timestamp,used_mib,total_mib"
    assert lines[1:] == [f"{stamp},{used},{total}" for stamp, used, total in samples]
    assert len(samples) >= 2


def test_follow_writes_the_samples_to_the_csv_while_the_command_still_runs(tmp_path):
    out = tmp_path / "log.csv"
    watcher = f"import pathlib, time\nlog = pathlib.Path({str(out)!r})\ndeadline = time.monotonic() + 5\nwhile time.monotonic() < deadline:\n if log.exists() and len(log.read_text().splitlines()) > {BRIEF_SAMPLES}:\n  raise SystemExit(0)\n time.sleep(0.02)\nraise SystemExit(3)"
    code, samples = vram_log.follow(python(BRIEF_SAMPLER), python(watcher), out, settle_seconds=0.0)
    assert code == 0
    assert len(samples) == BRIEF_SAMPLES


def test_follow_returns_the_exit_code_of_the_command(tmp_path):
    code, _ = vram_log.follow(python(STEADY_SAMPLER), python("raise SystemExit(7)"), tmp_path / "log.csv", settle_seconds=0.0)
    assert code == 7


def stopped(pid_file):
    pid = int(pid_file.read_text())
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def recording_sampler(pid_file):
    return python(f"import os, time\nopen({str(pid_file)!r}, 'w').write(str(os.getpid()))\nwhile True:\n print('2026/12/17 02:00:01.000, 100, 1000', flush=True)\n time.sleep(0.02)")


def test_the_sampler_is_stopped_after_a_normal_run_and_after_a_failing_command(tmp_path):
    for index, command in enumerate((python("pass"), python("raise SystemExit(1)"))):
        pid_file = tmp_path / f"pid{index}"
        vram_log.follow(recording_sampler(pid_file), command, tmp_path / "log.csv", settle_seconds=0.0)
        assert stopped(pid_file)


def test_the_sampler_is_stopped_when_the_command_cannot_be_started(tmp_path):
    pid_file = tmp_path / "pid"
    with pytest.raises(OSError):
        vram_log.follow(recording_sampler(pid_file), [str(tmp_path / "missing-program")], tmp_path / "log.csv", settle_seconds=0.0)
    assert stopped(pid_file)


def test_follow_gives_up_when_the_sampler_exits_without_a_sample(tmp_path):
    with pytest.raises(RuntimeError, match="sampler"):
        vram_log.follow(python("raise SystemExit(1)"), python("pass"), tmp_path / "log.csv", settle_seconds=0.0, start_timeout=5.0)


def test_follow_gives_up_when_the_sampler_stays_silent_and_does_not_run_the_command(tmp_path):
    pid_file = tmp_path / "pid"
    ran = tmp_path / "ran"
    silent = python(f"import os, time\nopen({str(pid_file)!r}, 'w').write(str(os.getpid()))\ntime.sleep(30)")
    with pytest.raises(RuntimeError, match="sample"):
        vram_log.follow(silent, python(f"open({str(ran)!r}, 'w')"), tmp_path / "log.csv", settle_seconds=0.0, start_timeout=0.3)
    assert not ran.exists()
    assert stopped(pid_file)


def test_the_command_line_runs_the_command_prints_the_summary_and_returns_its_exit_code(tmp_path, capsys):
    out = tmp_path / "log.csv"
    argv = ["--out", str(out), "--sampler", shlex.join(python(STEADY_SAMPLER)), "--settle", "0", "--", sys.executable, "-c", "raise SystemExit(5)"]
    code, output = run_main(vram_log, argv, capsys)
    printed = json.loads(output.out)
    assert code == 5
    assert printed["exit_code"] == 5
    assert printed["peak_mib"] == 100
    assert printed["samples"] >= 1
    assert out.is_file()


def test_the_command_line_reports_a_missing_sampler_program_with_exit_two(tmp_path, capsys):
    code, output = run_main(vram_log, ["--out", str(tmp_path / "log.csv"), "--sampler", "no-such-sampler-program", "--", sys.executable, "-c", "pass"], capsys)
    assert code == 2
    assert output.out == ""
    assert output.err.strip()


def lora_file(path, rank, rename=None, extra=None):
    tensors = {
        "blocks.0.attn.lora_down.weight": torch.zeros(rank, 8),
        "blocks.0.attn.lora_up.weight": torch.zeros(6, rank),
        "blocks.0.attn.alpha": torch.tensor(float(rank)),
    }
    if rename:
        tensors[rename[1]] = tensors.pop(rename[0])
    tensors.update(extra or {})
    save_file(tensors, str(path), metadata={"format": "pt"})
    return path


def test_the_header_lists_dtype_and_shape_of_each_tensor_without_the_metadata(tmp_path):
    header = compare_public_keys.read_header(lora_file(tmp_path / "a.safetensors", 4))
    assert header == {
        "blocks.0.attn.lora_down.weight": ("F32", (4, 8)),
        "blocks.0.attn.lora_up.weight": ("F32", (6, 4)),
        "blocks.0.attn.alpha": ("F32", ()),
    }


@pytest.mark.parametrize("content", [b"", b"abc", b"\xff" * 8 + b"{}", (5).to_bytes(8, "little") + b"nope!", (2).to_bytes(8, "little") + b"[]"])
def test_a_file_that_is_not_safetensors_is_refused_with_a_clear_message(tmp_path, content):
    (tmp_path / "bad.safetensors").write_bytes(content)
    with pytest.raises(ValueError, match="safetensors"):
        compare_public_keys.read_header(tmp_path / "bad.safetensors")


def compared(tmp_path, ours_rank, theirs_rank, **options):
    ours = compare_public_keys.read_header(lora_file(tmp_path / "ours.safetensors", ours_rank))
    theirs = compare_public_keys.read_header(lora_file(tmp_path / "theirs.safetensors", theirs_rank, **options))
    return compare_public_keys.compare(ours, theirs)


def test_files_that_differ_only_in_rank_have_the_same_layout_and_report_both_ranks(tmp_path):
    result = compared(tmp_path, 4, 16)
    assert result["same_layout"] is True
    assert (result["rank_ours"], result["rank_theirs"], result["common"]) == ([4], [16], 3)
    assert (result["only_ours"], result["only_theirs"], result["shape_differences"]) == ([], [], [])


def test_a_renamed_key_is_listed_on_both_sides_and_breaks_the_layout(tmp_path):
    result = compared(tmp_path, 4, 4, rename=("blocks.0.attn.alpha", "blocks.0.attn.scale"))
    assert result["only_ours"] == ["blocks.0.attn.alpha"]
    assert result["only_theirs"] == ["blocks.0.attn.scale"]
    assert result["common"] == 2
    assert result["same_layout"] is False


def test_a_shape_that_differs_beyond_the_rank_is_reported_with_both_shapes(tmp_path):
    result = compared(tmp_path, 4, 4, extra={"blocks.0.attn.lora_up.weight": torch.zeros(7, 4)})
    assert result["shape_differences"] == [{"name": "blocks.0.attn.lora_up.weight", "ours": [6, 4], "theirs": [7, 4]}]
    assert result["same_layout"] is False


def test_the_command_line_exits_zero_for_the_same_layout_and_one_otherwise(tmp_path, capsys):
    ours = lora_file(tmp_path / "ours.safetensors", 4)
    same = lora_file(tmp_path / "same.safetensors", 8)
    other = lora_file(tmp_path / "other.safetensors", 8, rename=("blocks.0.attn.alpha", "x"))
    code, output = run_main(compare_public_keys, ["--ours", str(ours), "--theirs", str(same)], capsys)
    assert (code, json.loads(output.out)["same_layout"]) == (0, True)
    code, output = run_main(compare_public_keys, ["--ours", str(ours), "--theirs", str(other)], capsys)
    assert (code, json.loads(output.out)["same_layout"]) == (1, False)


def test_the_command_line_exits_two_for_an_unreadable_file(tmp_path, capsys):
    ours = lora_file(tmp_path / "ours.safetensors", 4)
    (tmp_path / "bad.safetensors").write_bytes(b"abc")
    for theirs in (tmp_path / "bad.safetensors", tmp_path / "missing.safetensors"):
        code, output = run_main(compare_public_keys, ["--ours", str(ours), "--theirs", str(theirs)], capsys)
        assert code == 2
        assert output.out == ""
        assert output.err.strip()


def test_a_gain_equal_to_the_threshold_passes():
    result = identity_score.verdict([0.5, 0.5], [0.0, 1.0], 2, 2, sigmas=0.0, minimum_faces=2)
    assert (result["gain"], result["threshold"], result["passed"]) == (0.0, 0.0, True)


def test_scores_are_cosines_even_when_the_reference_is_not_normalised():
    assert identity_score.scores([[3.0, 0.0], [0.0, 2.0]], [5.0, 0.0]) == [1.0, 0.0]


def test_alpha_tensors_of_different_shapes_are_not_a_shape_difference():
    ours = {"layer.alpha": ("F32", ()), "layer.lora_down.weight": ("F32", (4, 8))}
    theirs = {"layer.alpha": ("F32", (1,)), "layer.lora_down.weight": ("F32", (8, 8))}
    result = compare_public_keys.compare(ours, theirs)
    assert result["shape_differences"] == []
    assert result["same_layout"]


OURS_DIALECT = {
    "lora_unet_layers_0_proj_q.lora_down.weight": ("F32", (16, 8)),
    "lora_unet_layers_0_proj_q.lora_up.weight": ("F32", (6, 16)),
    "lora_unet_layers_0_proj_q.alpha": ("F32", ()),
}


def dialect(stem, down, up, rank=16, alpha=True, width_in=8, width_out=6):
    header = {f"{stem}.{down}": ("BF16", (rank, width_in)), f"{stem}.{up}": ("BF16", (width_out, rank))}
    if alpha:
        header[f"{stem}.alpha"] = ("BF16", ())
    return header


@pytest.mark.parametrize("stem", ["diffusion_model.layers.0.proj.q", "layers.0.proj.q", "lora_unet_layers_0_proj_q"])
def test_the_same_module_written_in_another_key_dialect_has_the_same_layout(stem):
    result = compare_public_keys.compare(OURS_DIALECT, dialect(stem, "lora_down.weight", "lora_up.weight", rank=24))
    assert (result["only_ours"], result["only_theirs"], result["shape_differences"]) == ([], [], [])
    assert (result["common"], result["rank_ours"], result["rank_theirs"]) == (3, [16], [24])
    assert result["same_layout"] is True
    assert result["same_modules"] is True


def test_a_file_with_a_and_b_matrices_and_no_alpha_has_the_same_modules_but_not_the_same_layout():
    theirs = dialect("diffusion_model.layers.0.proj.q", "lora_A.weight", "lora_B.weight", rank=32, alpha=False)
    result = compare_public_keys.compare(OURS_DIALECT, theirs)
    assert result["only_ours"] == ["lora_unet_layers_0_proj_q.alpha"]
    assert (result["only_theirs"], result["shape_differences"]) == ([], [])
    assert (result["common"], result["rank_theirs"]) == (2, [32])
    assert result["same_modules"] is True
    assert result["same_layout"] is False


def test_a_fused_projection_on_the_other_side_is_listed_under_its_own_names_and_breaks_the_modules():
    theirs = dialect("diffusion_model.layers.0.proj.qkv", "lora_A.weight", "lora_B.weight", alpha=False, width_out=18)
    result = compare_public_keys.compare(OURS_DIALECT, theirs)
    assert result["only_ours"] == sorted(OURS_DIALECT)
    assert result["only_theirs"] == sorted(theirs)
    assert (result["common"], result["same_modules"], result["same_layout"]) == (0, False, False)


def test_a_shape_difference_across_dialects_is_reported_under_our_name():
    theirs = dialect("diffusion_model.layers.0.proj.q", "lora_A.weight", "lora_B.weight", rank=32, alpha=False, width_in=9)
    result = compare_public_keys.compare(OURS_DIALECT, theirs)
    assert result["shape_differences"] == [{"name": "lora_unet_layers_0_proj_q.lora_down.weight", "ours": [16, 8], "theirs": [32, 9]}]
    assert (result["same_modules"], result["same_layout"]) == (False, False)


def test_a_module_trained_on_one_side_only_breaks_the_modules():
    theirs = {**dialect("layers.0.proj.q", "lora_A.weight", "lora_B.weight", alpha=False), **dialect("layers.1.proj.q", "lora_A.weight", "lora_B.weight", alpha=False)}
    result = compare_public_keys.compare(OURS_DIALECT, theirs)
    assert result["only_theirs"] == ["layers.1.proj.q.lora_A.weight", "layers.1.proj.q.lora_B.weight"]
    assert result["same_modules"] is False


def test_a_tensor_that_is_no_low_rank_matrix_is_listed_without_changing_the_modules():
    theirs = {**dialect("layers.0.proj.q", "lora_A.weight", "lora_B.weight", alpha=False), "text_embedder.bias": ("BF16", (6,))}
    result = compare_public_keys.compare(OURS_DIALECT, theirs)
    assert result["only_theirs"] == ["text_embedder.bias"]
    assert (result["same_modules"], result["same_layout"]) == (True, False)


def finished_run(folder):
    (folder / "checkpoints" / "step-00000300").mkdir(parents=True)
    (folder / "checkpoints" / "step-00000300" / "lora.safetensors").write_bytes(b"weights")
    config = {"samples": {"steps": 50, "cfg": 3.0}, "memory_preset": {"id": "p", "text_encoder_on_cpu": True}, "cache_dir": "/cache"}
    (folder / "config.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    return folder


def test_a_scratch_run_copies_the_config_of_a_run_with_the_settings_given_and_can_reach_its_checkpoints(tmp_path):
    source = finished_run(tmp_path / "run")
    target = tmp_path / "scratch"

    assert scratch_run.main([
        "--from", str(source), "--to", str(target), "--set", "samples.steps=25", "--set", "memory_preset.text_encoder_gpu_min_free_mib=9500",
        "--set", 'cache_dir="/elsewhere"', "--link-checkpoints",
    ]) == scratch_run.EXIT_OK
    config = yaml.safe_load((target / "config.yaml").read_text(encoding="utf-8"))
    assert config == {
        "samples": {"steps": 25, "cfg": 3.0},
        "memory_preset": {"id": "p", "text_encoder_on_cpu": True, "text_encoder_gpu_min_free_mib": 9500},
        "cache_dir": "/elsewhere",
    }
    assert (target / "checkpoints" / "step-00000300" / "lora.safetensors").read_bytes() == b"weights"
    assert yaml.safe_load((source / "config.yaml").read_text(encoding="utf-8"))["samples"]["steps"] == 50


def test_a_scratch_run_without_checkpoints_has_only_its_config(tmp_path):
    target = tmp_path / "scratch"
    assert scratch_run.main(["--from", str(finished_run(tmp_path / "run")), "--to", str(target)]) == scratch_run.EXIT_OK
    assert [path.name for path in target.iterdir()] == ["config.yaml"]


@pytest.mark.parametrize("settings", [["samples.missing.steps=1"], ["samples.steps.deeper=1"]], ids=["unknown section", "value as section"])
def test_a_scratch_run_refuses_a_setting_that_names_no_section_and_creates_nothing(tmp_path, settings):
    target = tmp_path / "scratch"
    arguments = [item for text in settings for item in ("--set", text)]
    assert scratch_run.main(["--from", str(finished_run(tmp_path / "run")), "--to", str(target), *arguments]) == scratch_run.EXIT_UNUSABLE
    assert not target.exists()


def test_a_scratch_run_never_writes_into_a_folder_that_exists(tmp_path):
    target = tmp_path / "scratch"
    target.mkdir()
    (target / "keep").write_text("mine", encoding="utf-8")
    assert scratch_run.main(["--from", str(finished_run(tmp_path / "run")), "--to", str(target)]) == scratch_run.EXIT_UNUSABLE
    assert [path.name for path in target.iterdir()] == ["keep"]


@pytest.mark.parametrize("text", ["samples.steps", "=3", "samples.steps=not json"])
def test_a_setting_that_is_not_a_dotted_key_and_a_json_value_is_refused_on_the_command_line(tmp_path, text):
    with pytest.raises(SystemExit):
        scratch_run.parser().parse_args(["--from", "a", "--to", "b", "--set", text])
