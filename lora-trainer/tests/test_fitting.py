from types import SimpleNamespace

import pytest

from backend import fitting, gpu_guard
from backend.errors import Invalid

MIB = 1024 * 1024
FORMAT = "int8_convrot"
WEIGHTS = 5000
NEED = 9000 + gpu_guard.HEADROOM_MIB
BLOCK = 100
WORKING = 4000
BLOCKS = 40
PRESET = {
    "id": "small-12gb", "format": FORMAT, "vram_gb": [11.5, 16], "ram_gb_min": 24, "offloaded_blocks": 0, "compile": "blocks",
    "decode_on_cpu": True,
    "measured": {
        "driver_peak_mib": 10000, "render_peak_mib": 9500, "idle_mib": 1000, "steps_per_second": [0.4], "preservation_slowdown": 2.0,
        "weights_mib": WEIGHTS,
    },
}


def adapter(presets=(PRESET,), blocks=BLOCKS):
    return SimpleNamespace(
        family="moss_image", label="MOSS-Image", memory_presets=presets, block_bytes=lambda path: [BLOCK * MIB] * blocks,
        weight_bytes=lambda path: path.stat().st_size, working_mib=WORKING, ram_gb_min=24, resolutions=(512, 1024),
    )


def weights(tmp_path, mib):
    path = tmp_path / "weights.safetensors"
    with open(path, "wb") as handle:
        handle.truncate(mib * MIB)
    return path


def choose(total, path=None, denoiser_format=FORMAT, **options):
    return fitting.choose(adapter(**options), denoiser_format, path, total)


@pytest.mark.parametrize("total", [None, 11776, 12282, 16384])
def test_a_card_of_the_measured_size_or_of_unknown_size_keeps_the_measured_preset(total):
    assert choose(total) == PRESET


def test_a_larger_card_decodes_the_samples_on_the_card():
    assert choose(24576) == {**PRESET, "decode_on_cpu": False}


def test_a_smaller_card_keeps_just_enough_blocks_in_the_memory_of_the_server():
    total = 8192
    preset = choose(total)
    room = total - fitting.DESKTOP_MIB
    count = preset["offloaded_blocks"]

    assert gpu_guard.preset_need_mib(preset) <= room < gpu_guard.preset_need_mib(preset) + BLOCK
    assert gpu_guard.preset_need_mib(preset) == NEED - count * BLOCK + fitting.STAGED_BLOCKS * BLOCK
    assert (preset["id"], preset["compile"], preset["ram_gb_min"]) == (f"small-12gb-{count}-blocks-in-ram", "off", 24 + 4)


def test_a_fitted_preset_is_marked_as_an_estimate_and_gives_no_speed():
    measured = choose(8192)["measured"]

    assert measured["estimated"] is True
    assert not {"steps_per_second", "preservation_slowdown"} & set(measured)
    assert "estimated" not in PRESET["measured"]


def test_a_card_that_cannot_hold_the_model_even_with_every_block_in_ram_is_refused_with_the_size_it_takes():
    with pytest.raises(Invalid) as caught:
        choose(6144)

    assert caught.value.code == "card_too_small"
    assert caught.value.message == "The graphics card has 6 GB of memory and MOSS-Image needs about 8 GB with this file."
    assert choose(8 * 1024)["offloaded_blocks"] <= BLOCKS


def test_a_format_nobody_measured_needs_what_its_heavier_weights_add_to_the_measured_format(tmp_path):
    path = weights(tmp_path, WEIGHTS + 5000)

    large = choose(24576, path, "bf16")
    small = choose(12282, path, "bf16", blocks=2 * BLOCKS)

    assert gpu_guard.preset_need_mib(large) == NEED + 5000
    assert (large["id"], large["format"], large["offloaded_blocks"], large["ram_gb_min"]) == ("moss-image-bf16", "bf16", 0, 29)
    assert large["measured"]["estimated"] is True
    assert small["offloaded_blocks"] > 0 and gpu_guard.preset_need_mib(small) <= 12282 - fitting.DESKTOP_MIB


def test_a_format_nobody_measured_has_no_preset_when_no_weights_were_weighed():
    unweighed = {**PRESET, "measured": {name: value for name, value in PRESET["measured"].items() if name != "weights_mib"}}

    assert choose(24576, None, "bf16", presets=(unweighed,)) is None


def untried(total, tmp_path, mib=WEIGHTS, **options):
    return choose(total, weights(tmp_path, mib), presets=(), **options)


def test_a_family_nobody_measured_needs_its_weights_and_its_working_memory(tmp_path):
    preset = untried(12282, tmp_path)

    assert gpu_guard.preset_need_mib(preset) == WEIGHTS + WORKING + gpu_guard.HEADROOM_MIB
    assert (preset["id"], preset["format"], preset["offloaded_blocks"], preset["compile"]) == ("moss-image-int8_convrot", FORMAT, 0, "off")
    assert (preset["text_encoder_on_cpu"], preset["decode_on_cpu"], preset["gradient_checkpointing"]) == (True, True, "all")
    assert (preset["measured"]["estimated"], preset["measured"]["pixels"]) == (True, 1048576)
    assert not {"steps_per_second", "preservation_slowdown", "date"} & set(preset["measured"])


def test_a_family_nobody_measured_keeps_blocks_in_ram_when_the_card_cannot_hold_the_whole_model(tmp_path):
    preset = untried(12282, tmp_path, mib=9000, blocks=60)

    assert preset["offloaded_blocks"] > 0
    assert gpu_guard.preset_need_mib(preset) <= 12282 - fitting.DESKTOP_MIB
    assert preset["id"] == f"moss-image-int8_convrot-{preset['offloaded_blocks']}-blocks-in-ram"


def test_a_family_nobody_measured_decodes_on_a_large_card_and_is_refused_on_one_too_small(tmp_path):
    assert untried(24576, tmp_path)["decode_on_cpu"] is False
    with pytest.raises(Invalid) as caught:
        untried(6144, tmp_path, blocks=3)
    assert caught.value.code == "card_too_small"
