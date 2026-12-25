import functools
import importlib
import shutil
import sysconfig

import pytest
import torch
from PIL import Image

from test_lora_trainer_moss_io import caption_encoder, vae_file  # noqa: F401
from test_lora_trainer_support import DEPTH, DIM, engine  # noqa: F401
from test_lora_trainer_tiny_run import (
    denoiser_128, events, finished, lora_weights, make_run, of_type, run,  # noqa: F401
)

MEBIBYTE = 1024 * 1024
GRAPHICS_CARD = torch.device("cuda")
PROCESSOR = torch.device("cpu")
READING = {
    "allocated_mb": 1.0, "reserved_mb": 2.0, "peak_allocated_mb": 50.0, "peak_reserved_mb": 60.0, "free_mb": 3.0, "total_mb": 4.0,
}
SAMPLED = {"samples.every_steps": 2, "training.max_steps": 2}
STEPS = 2


def hardware():
    return importlib.import_module("engine.hardware")


def compilation():
    return importlib.import_module("engine.compilation")


def memory():
    return importlib.import_module("engine.memory")


def warnings_of(run_dir):
    return [event["message"] for event in of_type(events(run_dir), "warning")]


def failing_backend(graph, inputs):
    raise RuntimeError("this backend cannot compile")


@pytest.fixture
def fresh_compiler():
    torch._dynamo.reset()
    yield
    torch._dynamo.reset()


@pytest.fixture
def readings(engine, monkeypatch):
    resets = []
    monkeypatch.setattr(hardware(), "memory_reading", lambda device: dict(READING))
    monkeypatch.setattr(hardware(), "reset_peaks", resets.append)
    return resets


def test_the_memory_reading_of_the_graphics_card_gives_current_peak_and_free_mebibytes_and_nothing_on_the_processor(engine, monkeypatch):
    values = {"memory_allocated": 1, "memory_reserved": 2, "max_memory_allocated": 3, "max_memory_reserved": 4}
    for name, mebibytes in values.items():
        monkeypatch.setattr(torch.cuda, name, lambda device, mebibytes=mebibytes: mebibytes * MEBIBYTE)
    monkeypatch.setattr(torch.cuda, "mem_get_info", lambda device: (5 * MEBIBYTE, 12 * MEBIBYTE))
    assert hardware().memory_reading(GRAPHICS_CARD) == {
        "allocated_mb": 1.0, "reserved_mb": 2.0, "peak_allocated_mb": 3.0, "peak_reserved_mb": 4.0, "free_mb": 5.0, "total_mb": 12.0,
    }
    assert hardware().memory_reading(PROCESSOR) is None


def test_a_run_on_the_processor_writes_no_memory_event(make_run):
    run_dir = make_run(**SAMPLED)
    assert run(run_dir) == 0
    assert of_type(events(run_dir), "memory") == []


def test_every_phase_ends_with_one_memory_event_and_the_peaks_start_again_after_it(make_run, readings):
    run_dir = make_run(**SAMPLED)
    assert run(run_dir) == 0
    found = events(run_dir)
    phases = [event["phase"] for event in of_type(found, "phase")]
    noted = of_type(found, "memory")
    assert phases == ["caching_text", "caching_latents", "training", "sampling", "training", "sampling"]
    assert [event["phase"] for event in noted] == phases
    assert all({key: event[key] for key in READING} == READING for event in noted)
    assert noted[-1]["step"] == STEPS
    assert len(readings) == len(noted)
    assert [event["type"] for event in found][-2:] == ["memory", "finished"]


def test_the_progress_peaks_stay_the_highest_of_the_run_after_a_phase_reading(make_run, readings, monkeypatch):
    monkeypatch.setattr(hardware(), "memory_peaks", lambda device: (2.0, 3.0))
    run_dir = make_run(training__max_steps=1)
    assert run(run_dir) == 0
    assert [(event["vram_peak_mb"], event["vram_reserved_mb"]) for event in of_type(events(run_dir), "progress")] == [(50.0, 60.0)]


def test_decoding_goes_to_the_processor_only_when_the_memory_preset_asks_for_it(make_run, monkeypatch):
    asked = []
    choose = hardware().decode_device

    def spy(config, device):
        asked.append(config.memory_preset.decode_on_cpu)
        return choose(config, device)

    monkeypatch.setattr(hardware(), "decode_device", spy)
    run_dir = make_run(memory_preset__decode_on_cpu=True, **SAMPLED)
    assert run(run_dir) == 0
    assert asked == [True] * len(of_type(events(run_dir), "sample"))
    assert asked
    preset = type("Config", (), {"memory_preset": type("Preset", (), {"decode_on_cpu": True})})
    assert choose(preset, GRAPHICS_CARD) == PROCESSOR
    preset.memory_preset.decode_on_cpu = False
    assert choose(preset, GRAPHICS_CARD) == GRAPHICS_CARD


def test_the_unchecked_blocks_reach_the_checkpointing_of_the_model_blocks(make_run, monkeypatch):
    calls = []
    enable = memory().enable_checkpointing

    def spy(blocks, unchecked=0):
        calls.append((len(blocks), unchecked))
        return enable(blocks, unchecked)

    monkeypatch.setattr(memory(), "enable_checkpointing", spy)
    run_dir = make_run(memory_preset__unchecked_blocks=1, training__max_steps=1)
    assert run(run_dir) == 0
    assert calls == [(DEPTH, 1)]


def run_out_of_memory_at(monkeypatch, step):
    trainer = importlib.import_module("engine.training").Trainer
    forward, failures = trainer.micro_step, []

    def hooked(self, batch):
        loss = forward(self, batch)
        if self.step == step - 1 and self.denoiser.keeps_blocks:
            failures.append(step)
            raise torch.OutOfMemoryError("CUDA out of memory")
        return loss

    monkeypatch.setattr(trainer, "micro_step", hooked)
    return failures


@pytest.mark.parametrize("step", [1, 3])
@pytest.mark.parametrize("compiled", [False, True])
def test_a_run_whose_kept_blocks_do_not_fit_goes_on_without_them_to_the_same_weights(make_run, monkeypatch, fresh_compiler, step, compiled):
    monkeypatch.setattr(compilation(), "missing_for_compilation", lambda device: None)
    monkeypatch.setattr(memory(), "compile_blocks", functools.partial(memory().compile_blocks, backend="eager"))
    mode = {"memory_preset__compile": "blocks"} if compiled else {}
    plain = make_run("plain", **mode)
    assert run(plain) == 0
    failures = run_out_of_memory_at(monkeypatch, step)
    kept = make_run("kept", memory_preset__unchecked_blocks=1, **mode)
    assert run(kept) == 0
    assert failures == [step]
    (warning,) = warnings_of(kept)
    assert warning.startswith("the graphics card ran out of memory with 1 blocks kept")
    assert finished(kept)["step"] == 4
    for name, tensor in lora_weights(plain, 4).items():
        torch.testing.assert_close(lora_weights(kept, 4)[name], tensor, atol=1e-6, rtol=0)


def test_a_run_that_keeps_no_block_still_ends_when_the_card_runs_out_of_memory(make_run, monkeypatch):
    trainer = importlib.import_module("engine.training").Trainer

    def full(self, batch):
        raise torch.OutOfMemoryError("CUDA out of memory")

    monkeypatch.setattr(trainer, "micro_step", full)
    run_dir = make_run(memory_preset__unchecked_blocks=1)
    assert run(run_dir) == 1
    assert len(warnings_of(run_dir)) == 1
    assert of_type(events(run_dir), "error")[-1]["class"] == "out_of_memory"


@pytest.mark.parametrize("key", ["unchecked_blocks", "offloaded_blocks"])
def test_more_unchecked_or_offloaded_blocks_than_the_model_has_fail_the_run_as_a_config_error(make_run, key):
    run_dir = make_run(**{f"memory_preset__{key}": DEPTH + 1, "training__max_steps": 1})
    assert run(run_dir) == 1
    error = of_type(events(run_dir), "error")[-1]
    assert error["class"] == "config"
    assert key in error["message"]


def test_offloaded_blocks_are_not_part_of_the_model_when_it_moves_to_the_card(make_run, monkeypatch):
    moved = []
    adapter = importlib.import_module("engine.families.moss_image").MossImageAdapter
    move = adapter.move

    def spy(self, component, device):
        if hasattr(component, "layers"):
            moved.append([len(list(block.parameters())) > 0 for block in component.layers])
        return move(self, component, device)

    monkeypatch.setattr(adapter, "move", spy)
    assert run(make_run(memory_preset__offloaded_blocks=1, training__max_steps=1)) == 0
    assert moved == [[False] + [True] * (DEPTH - 1)]


def test_offloaded_blocks_train_to_the_same_weights_and_draw_the_same_samples_as_plain_ones(make_run, monkeypatch):
    staged = []

    def stage(home):
        staged.append(home.shape)
        return home.clone()

    monkeypatch.setattr(memory(), "offload_blocks", functools.partial(memory().offload_blocks, stage=stage))
    plain = make_run("plain", **SAMPLED)
    offloaded = make_run("offloaded", memory_preset__offloaded_blocks=DEPTH, **SAMPLED)
    assert run(plain) == 0
    assert run(offloaded) == 0
    assert staged
    for name, tensor in lora_weights(plain, STEPS).items():
        torch.testing.assert_close(lora_weights(offloaded, STEPS)[name], tensor, atol=1e-6, rtol=0)
    plain_pixels, offloaded_pixels = sample_pixels(plain), sample_pixels(offloaded)
    assert plain_pixels and plain_pixels.keys() == offloaded_pixels.keys()
    assert all(torch.equal(plain_pixels[name], offloaded_pixels[name]) for name in plain_pixels)


def test_compiling_on_the_processor_is_skipped_with_a_warning_and_the_run_trains_as_without_it(make_run):
    plain = make_run("plain")
    asked = make_run("asked", memory_preset__compile="blocks")
    assert run(plain) == 0
    assert run(asked) == 0
    assert warnings_of(asked) == [compilation().COMPILE_SKIPPED.format(reason=compilation().NOT_ON_CARD)]
    for name, tensor in lora_weights(plain, 4).items():
        torch.testing.assert_close(lora_weights(asked, 4)[name], tensor, atol=0, rtol=0)


def test_compiled_blocks_train_to_the_same_weights_as_plain_ones(make_run, monkeypatch, fresh_compiler):
    monkeypatch.setattr(compilation(), "missing_for_compilation", lambda device: None)
    monkeypatch.setattr(memory(), "compile_blocks", functools.partial(memory().compile_blocks, backend="eager"))
    plain = make_run("plain", training__max_steps=STEPS)
    compiled = make_run("compiled", memory_preset__compile="blocks", training__max_steps=STEPS)
    assert run(plain) == 0
    assert run(compiled) == 0
    assert warnings_of(compiled) == []
    for name, tensor in lora_weights(plain, STEPS).items():
        torch.testing.assert_close(lora_weights(compiled, STEPS)[name], tensor, atol=1e-6, rtol=0)


def test_a_compiler_failing_at_the_first_step_leaves_a_warning_and_the_same_weights_as_a_plain_run(make_run, monkeypatch, fresh_compiler):
    monkeypatch.setattr(compilation(), "missing_for_compilation", lambda device: None)
    monkeypatch.setattr(memory(), "compile_blocks", functools.partial(memory().compile_blocks, backend=failing_backend))
    plain = make_run("plain")
    failed = make_run("failed", memory_preset__compile="blocks")
    assert run(plain) == 0
    assert run(failed) == 0
    assert len(warnings_of(failed)) == 1
    assert warnings_of(failed)[0].startswith("the compiled blocks failed at the first step")
    assert finished(failed)["step"] == 4
    for name, tensor in lora_weights(plain, 4).items():
        torch.testing.assert_close(lora_weights(failed, 4)[name], tensor, atol=0, rtol=0)


def test_a_compiler_that_fails_does_not_end_a_run_that_draws_samples_before_its_first_step(make_run, monkeypatch, fresh_compiler):
    monkeypatch.setattr(compilation(), "missing_for_compilation", lambda device: None)
    monkeypatch.setattr(memory(), "compile_blocks", functools.partial(memory().compile_blocks, backend=failing_backend))
    plain = make_run("plain", **SAMPLED)
    failed = make_run("failed", memory_preset__compile="blocks", **SAMPLED)
    assert run(plain) == 0
    assert run(failed) == 0
    assert len(warnings_of(failed)) == 1
    plain_pixels, failed_pixels = sample_pixels(plain), sample_pixels(failed)
    assert plain_pixels and plain_pixels.keys() == failed_pixels.keys()
    assert all(torch.equal(plain_pixels[name], failed_pixels[name]) for name in plain_pixels)


def test_without_triton_the_compile_check_names_it(engine, monkeypatch):
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
    assert compilation().missing_for_compilation(GRAPHICS_CARD) == compilation().NO_TRITON
    assert compilation().missing_for_compilation(PROCESSOR) == compilation().NOT_ON_CARD


def test_without_a_c_compiler_the_compile_check_names_it(engine, monkeypatch, tmp_path):
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: object())
    (tmp_path / "Python.h").write_text("")
    monkeypatch.setattr(sysconfig, "get_paths", lambda: {"include": str(tmp_path)})
    monkeypatch.delenv("CC", raising=False)
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert compilation().missing_for_compilation(GRAPHICS_CARD) == compilation().NO_C_COMPILER
    monkeypatch.setenv("CC", "/opt/cc")
    assert compilation().missing_for_compilation(GRAPHICS_CARD) is None
    monkeypatch.delenv("CC")
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/gcc" if name == "gcc" else None)
    assert compilation().missing_for_compilation(GRAPHICS_CARD) is None


def test_without_python_headers_the_compile_check_names_them(engine, monkeypatch, tmp_path):
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: object())
    monkeypatch.setenv("CC", "/opt/cc")
    monkeypatch.delenv("CPATH", raising=False)
    monkeypatch.delenv("C_INCLUDE_PATH", raising=False)
    monkeypatch.setattr(sysconfig, "get_paths", lambda: {"include": str(tmp_path / "none")})
    assert compilation().missing_for_compilation(GRAPHICS_CARD) == compilation().NO_PYTHON_HEADERS
    (tmp_path / "Python.h").write_text("")
    monkeypatch.setenv("C_INCLUDE_PATH", f"/nowhere:{tmp_path}")
    assert compilation().missing_for_compilation(GRAPHICS_CARD) is None
    monkeypatch.delenv("C_INCLUDE_PATH")
    monkeypatch.setattr(sysconfig, "get_paths", lambda: {"include": str(tmp_path)})
    assert compilation().missing_for_compilation(GRAPHICS_CARD) is None


def test_samples_before_training_left_out_start_the_samples_at_the_first_interval(make_run):
    run_dir = make_run(samples__at_start=False, **SAMPLED)
    assert run(run_dir) == 0
    assert {event["step"] for event in of_type(events(run_dir), "sample")} == {STEPS}


def test_samples_before_training_kept_draw_step_zero(make_run):
    run_dir = make_run(**SAMPLED)
    assert run(run_dir) == 0
    assert {event["step"] for event in of_type(events(run_dir), "sample")} == {0, STEPS}


@pytest.mark.parametrize("side, drawn", [(None, 32), (16, 16)])
def test_the_samples_are_drawn_at_the_sample_size_when_one_is_set(make_run, side, drawn):
    run_dir = make_run(samples__side=side, **SAMPLED) if side else make_run(**SAMPLED)
    assert run(run_dir) == 0
    for event in of_type(events(run_dir), "sample"):
        with Image.open(run_dir / event["path"]) as image:
            assert image.size == (drawn, drawn)


@pytest.mark.parametrize("on_processor, widened", [(True, 2), (False, 0)])
def test_the_autoencoder_is_widened_to_float32_before_each_pass_only_when_it_decodes_on_the_processor(make_run, monkeypatch, on_processor, widened):
    adapter = type(importlib.import_module("engine.families").get("moss_image"))
    calls = []
    widen = adapter.widen

    def spy(self, vae):
        calls.append(vae)
        return widen(self, vae)

    monkeypatch.setattr(adapter, "widen", spy)
    run_dir = make_run(memory_preset__decode_on_cpu=on_processor, **SAMPLED)
    assert run(run_dir) == 0
    assert len(calls) == widened


def speed_lora_file(folder):
    from safetensors.torch import save_file

    generator = torch.Generator().manual_seed(5)
    stem = "diffusion_model.layers.1.proj.qkv"
    state = {
        f"{stem}.lora_down.weight": torch.randn(2, DIM, generator=generator).to(torch.float16),
        f"{stem}.lora_up.weight": torch.randn(3 * DIM, 2, generator=generator).to(torch.float16),
        f"{stem}.alpha": torch.tensor(2.0),
    }
    path = folder / "turbo.safetensors"
    save_file(state, str(path))
    return path


def sample_pixels(run_dir):
    found = {}
    for event in of_type(events(run_dir), "sample"):
        with Image.open(run_dir / event["path"]) as image:
            found[event["path"]] = torch.tensor(list(image.getdata()))
    return found


def test_a_speed_lora_changes_the_samples_and_leaves_the_training_untouched(make_run, tmp_path):
    speed = {"model_id": "m9", "sha256": "a" * 64, "strength": 1.0, "path": str(speed_lora_file(tmp_path))}
    plain = make_run("plain", **SAMPLED)
    fast = make_run("fast", samples__speed_lora=speed, **SAMPLED)
    assert run(plain) == 0
    assert run(fast) == 0
    plain_pixels, fast_pixels = sample_pixels(plain), sample_pixels(fast)
    assert plain_pixels.keys() == fast_pixels.keys()
    assert all(not torch.equal(plain_pixels[name], fast_pixels[name]) for name in plain_pixels)
    for name, tensor in lora_weights(plain, STEPS).items():
        torch.testing.assert_close(lora_weights(fast, STEPS)[name], tensor, atol=0, rtol=0)
