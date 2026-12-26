import importlib
from types import SimpleNamespace

import torch
from PIL import Image

from src.platform.runtime.native.lora.key_mapping import map_lora_keys
from src.plugin_api import native
from test_lora_trainer_moss_io import caption_encoder, vae_file  # noqa: F401
from test_lora_trainer_support import engine  # noqa: F401
from test_lora_trainer_tiny_run import (
    CHECKPOINTS, IMAGES, SAMPLE_SIDE, cache_files, checkpoint_steps, denoiser_128, edit_config, events, finished, lora_weights,  # noqa: F401
    make_run, on_call, of_type, run,  # noqa: F401
)

PROMPTS = 2
TEXTS = len(IMAGES) + 1 + PROMPTS
FLIPS = 2
PROGRESS_FIELDS = ("step", "total", "loss", "loss_ema", "lr", "it_s", "vram_peak_mb", "vram_reserved_mb", "eta_s")
MEBIBYTE = 1024 * 1024
GRAPHICS_CARD = torch.device("cuda")
PROCESSOR = torch.device("cpu")


def ignore(count):
    return None


def test_the_caching_phases_store_one_text_entry_per_distinct_text_and_one_latent_entry_per_item_and_flip(make_run):
    run_dir = make_run(training__max_steps=1)
    assert run(run_dir) == 0
    assert len(cache_files(run_dir, "text")) == TEXTS
    assert len(cache_files(run_dir, "latents")) == len(IMAGES) * FLIPS
    phases = [event["phase"] for event in of_type(events(run_dir), "phase")]
    assert phases == ["caching_text", "caching_latents", "training"]
    assert [event["type"] for event in events(run_dir)][:2] == ["started", "phase"]
    assert (finished(run_dir)["status"], finished(run_dir)["step"]) == ("done", 1)


def test_a_second_run_on_complete_caches_loads_neither_the_text_encoder_nor_the_autoencoder(make_run, monkeypatch):
    run_dir = make_run(training__max_steps=1)
    assert run(run_dir) == 0
    calls = [on_call(monkeypatch, name, ignore) for name in ("load_text_encoder", "load_vae")]
    edit_config(run_dir, training__max_steps=2)
    assert run(run_dir) == 0
    assert calls == [[], []]
    assert finished(run_dir)["step"] == 2


def test_a_changed_text_encoder_digest_makes_the_old_text_entries_ignored(make_run, monkeypatch):
    run_dir = make_run(training__max_steps=1)
    assert run(run_dir) == 0
    calls = on_call(monkeypatch, "encode_captions", ignore)
    edit_config(run_dir, weights__text_encoder__sha256="d" * 64, training__max_steps=2)
    assert run(run_dir) == 0
    assert len(calls) == TEXTS
    assert len(cache_files(run_dir, "text")) == 2 * TEXTS


def preset(text_encoder_on_cpu, gpu_min_free_mib=None):
    return SimpleNamespace(memory_preset=SimpleNamespace(text_encoder_on_cpu=text_encoder_on_cpu, text_encoder_gpu_min_free_mib=gpu_min_free_mib))


def free_on_card(monkeypatch, mebibytes):
    asked = []

    def read(device=None):
        asked.append(device)
        return mebibytes * MEBIBYTE, 12288 * MEBIBYTE

    monkeypatch.setattr(torch.cuda, "mem_get_info", read)
    return asked


def test_the_text_encoder_goes_to_the_processor_only_when_the_memory_preset_asks_for_it(engine, monkeypatch):
    hardware = importlib.import_module("engine.hardware")
    asked = free_on_card(monkeypatch, 12000)
    assert hardware.text_encoder_device(preset(True), GRAPHICS_CARD) == PROCESSOR
    assert hardware.text_encoder_device(preset(False), GRAPHICS_CARD) == GRAPHICS_CARD
    assert hardware.text_encoder_device(preset(False), PROCESSOR) == PROCESSOR
    assert asked == []


def test_the_text_encoder_goes_to_the_card_when_the_preset_names_a_free_memory_the_card_has_and_to_the_processor_otherwise(engine, monkeypatch):
    hardware = importlib.import_module("engine.hardware")
    asked = free_on_card(monkeypatch, 9500)
    assert hardware.text_encoder_device(preset(True, 9500), GRAPHICS_CARD) == GRAPHICS_CARD
    assert hardware.text_encoder_device(preset(True, 9501), GRAPHICS_CARD) == PROCESSOR
    assert hardware.text_encoder_device(preset(True, 1), PROCESSOR) == PROCESSOR
    assert asked == [GRAPHICS_CARD, GRAPHICS_CARD]


def test_the_text_caching_phase_places_the_encoder_on_the_device_chosen_for_it_and_the_rest_on_the_run_device(make_run, caption_encoder, monkeypatch):
    hardware = importlib.import_module("engine.hardware")
    io = importlib.import_module("engine.families.moss_image_io")
    asked, placed, move = [], [], io.move

    def choose(config, device):
        asked.append((config.memory_preset.text_encoder_on_cpu, device))
        return GRAPHICS_CARD

    def spy(component, device):
        placed.append((component is caption_encoder, torch.device(device)))
        return move(component, PROCESSOR)

    monkeypatch.setattr(hardware, "text_encoder_device", choose)
    monkeypatch.setattr(io, "move", spy)
    run_dir = make_run(training__max_steps=1, memory_preset__text_encoder_on_cpu=True)
    assert run(run_dir) == 0
    assert asked == [(True, PROCESSOR)]
    assert [device for is_encoder, device in placed if is_encoder] == [GRAPHICS_CARD]
    assert {device for is_encoder, device in placed if not is_encoder} == {PROCESSOR}
    assert len(cache_files(run_dir, "text")) == TEXTS


def test_the_text_encoder_placed_on_the_card_is_let_go_and_the_card_cache_emptied_before_the_denoiser_loads(make_run, monkeypatch):
    hardware = importlib.import_module("engine.hardware")
    io = importlib.import_module("engine.families.moss_image_io")
    order = []
    released, move = hardware.release, io.move
    monkeypatch.setattr(io, "move", lambda component, device: move(component, PROCESSOR))
    monkeypatch.setattr(hardware, "text_encoder_device", lambda config, device: GRAPHICS_CARD)
    monkeypatch.setattr(hardware, "release", lambda device: (order.append("release"), released(device))[1])
    for name in ("load_text_encoder", "encode_captions", "load_vae", "load_denoiser"):
        on_call(monkeypatch, name, lambda count, name=name: order.append(name))
    run_dir = make_run(training__max_steps=1)
    assert run(run_dir) == 0
    encoded = len(order) - 1 - order[::-1].index("encode_captions")
    assert order.index("load_text_encoder") < encoded < order.index("load_denoiser")
    assert order[encoded + 1] == "release"


def test_the_memory_peaks_are_the_allocated_and_reserved_ones_of_the_graphics_card_and_absent_on_the_processor(engine, monkeypatch):
    hardware = importlib.import_module("engine.hardware")
    monkeypatch.setattr(torch.cuda, "max_memory_allocated", lambda: 2 * MEBIBYTE)
    monkeypatch.setattr(torch.cuda, "max_memory_reserved", lambda: 3 * MEBIBYTE)
    assert hardware.memory_peaks(GRAPHICS_CARD) == (2.0, 3.0)
    assert hardware.memory_peaks(PROCESSOR) == (None, None)


def test_a_progress_event_carries_the_allocated_peak_and_the_reserved_peak_under_their_own_names(make_run, monkeypatch):
    hardware = importlib.import_module("engine.hardware")
    monkeypatch.setattr(hardware, "memory_peaks", lambda device: (2.0, 3.0))
    run_dir = make_run(training__max_steps=1)
    assert run(run_dir) == 0
    assert [(event["vram_peak_mb"], event["vram_reserved_mb"]) for event in of_type(events(run_dir), "progress")] == [(2.0, 3.0)]


def test_a_sampling_phase_frees_the_cache_before_denoising_and_brings_the_autoencoder_in_only_to_decode(make_run, monkeypatch):
    hardware = importlib.import_module("engine.hardware")
    journal = importlib.import_module("engine.journal")
    io = importlib.import_module("engine.families.moss_image_io")
    adapter = importlib.import_module("engine.families").get("moss_image")
    trace, decoders = [], set()
    enter, empty_cache, move, decode, sample = journal.Journal.enter, hardware.empty_cache, io.move, io.decode, type(adapter).sample

    def entering(self, phase):
        trace.append(("phase", phase))
        return enter(self, phase)

    def emptying(device):
        trace.append(("empty", None))
        return empty_cache(device)

    def moving(component, device):
        trace.append(("move", id(component)))
        return move(component, device)

    def decoding(vae, latents):
        decoders.add(id(vae))
        trace.append(("decode", None))
        return decode(vae, latents)

    def sampling(self, *arguments):
        trace.append(("sample", None))
        return sample(self, *arguments)

    monkeypatch.setattr(journal.Journal, "enter", entering)
    monkeypatch.setattr(hardware, "empty_cache", emptying)
    monkeypatch.setattr(io, "move", moving)
    monkeypatch.setattr(io, "decode", decoding)
    monkeypatch.setattr(type(adapter), "sample", sampling)
    run_dir = make_run(training__max_steps=1, samples__every_steps=1)
    assert run(run_dir) == 0
    assert len(decoders) == 1
    names = ["autoencoder" if kind == "move" and detail in decoders else "other" if kind == "move" else detail or kind for kind, detail in trace]
    start = names.index("sampling")
    phase = names[start + 1:names.index("training", start)]
    one_image = ["sample", "empty", "autoencoder", "decode", "autoencoder"]
    assert phase == ["empty"] + one_image * PROMPTS + ["empty"]
    assert names[names.index("training", start):].count("sample") == PROMPTS


def test_twenty_steps_on_the_four_images_give_finite_losses_and_complete_progress_events(make_run):
    run_dir = make_run(training__max_steps=20)
    assert run(run_dir) == 0
    progress = of_type(events(run_dir), "progress")
    assert [event["step"] for event in progress] == list(range(1, 21))
    for event in progress:
        assert set(PROGRESS_FIELDS) <= set(event)
        assert event["total"] == 20
        assert torch.isfinite(torch.tensor([event["loss"], event["loss_ema"], event["lr"], event["it_s"]])).all()
        assert event["vram_peak_mb"] is None
        assert event["vram_reserved_mb"] is None
        assert event["eta_s"] >= 0
    assert progress[-1]["eta_s"] == 0


def test_training_changes_the_lora_weights(make_run):
    run_dir = make_run(training__max_steps=10)
    assert run(run_dir) == 0
    early, late = lora_weights(run_dir, 5), lora_weights(run_dir, 10)
    ups = [name for name in late if name.endswith("lora_up.weight")]
    assert all(late[name].abs().sum() > 0 for name in ups)
    assert any(not torch.equal(early[name], late[name]) for name in late)


def test_checkpoints_and_samples_come_at_their_period_and_at_the_end_once_per_step(make_run):
    run_dir = make_run(training__max_steps=12, samples__every_steps=5, checkpoints__keep_optimizer=False)
    assert run(run_dir) == 0
    found = events(run_dir)
    assert checkpoint_steps(run_dir) == [5, 10, 12]
    assert [(event["step"], event["path"]) for event in of_type(found, "checkpoint")] == [
        (step, f"{CHECKPOINTS}/step-{step:08d}") for step in (5, 10, 12)
    ]
    samples = of_type(found, "sample")
    assert [(event["step"], event["prompt_index"], event["seed"]) for event in samples] == [
        (step, index, seed) for step in (0, 5, 10, 12) for index, seed in enumerate((1, 2))
    ]
    for event in samples:
        assert event["path"] == f"samples/step-{event['step']:08d}-{event['prompt_index']}.png"
        with Image.open(run_dir / event["path"]) as image:
            assert (image.format, image.size, image.mode) == ("PNG", (SAMPLE_SIDE, SAMPLE_SIDE), "RGB")
    phases = [event["phase"] for event in of_type(found, "phase")]
    assert phases == ["caching_text", "caching_latents", "training"] + ["sampling", "training"] * 3 + ["sampling"]
    optimizers = sorted(path.parent.name for path in (run_dir / CHECKPOINTS).glob("*/optimizer.pt"))
    assert optimizers == ["step-00000012"]


def test_the_checkpoint_lora_file_is_read_by_the_core_lora_loader_with_no_unmatched_key(make_run, denoiser_128):
    run_dir = make_run(training__max_steps=2, checkpoints__every_steps=2)
    assert run(run_dir) == 0
    module = native.load_native_component(denoiser_128, "diffusion_model").module
    mapped, unmatched = map_lora_keys(dict(lora_weights(run_dir, 2)), module)
    assert unmatched == []
    assert len(mapped) == 12


def counts(found, phase):
    return [(event["done"], event["total"]) for event in of_type(found, "count") if event["phase"] == phase]


def since_last_start(found):
    starts = [index for index, event in enumerate(found) if event["type"] == "started"]
    return found[starts[-1]:]


def test_each_caching_phase_counts_the_entries_it_computes_right_after_entering_and_counts_none_on_a_complete_cache(make_run):
    run_dir = make_run(training__max_steps=1)
    assert run(run_dir) == 0
    found, latents = events(run_dir), len(IMAGES) * FLIPS
    assert counts(found, "caching_text") == [(done, TEXTS) for done in range(TEXTS + 1)]
    assert counts(found, "caching_latents") == [(done, latents) for done in range(latents + 1)]
    for phase in ("caching_text", "caching_latents"):
        entered = found.index(next(event for event in found if event.get("phase") == phase))
        assert found[entered + 1] == {**found[entered + 1], "type": "count", "phase": phase, "done": 0}
    edit_config(run_dir, training__max_steps=2)
    assert run(run_dir) == 0
    again = since_last_start(events(run_dir))
    assert (counts(again, "caching_text"), counts(again, "caching_latents")) == ([(0, 0)], [(0, 0)])


def test_each_sampling_phase_counts_its_images_from_zero_to_the_number_of_prompts(make_run):
    run_dir = make_run(training__max_steps=1, samples__every_steps=1)
    assert run(run_dir) == 0
    found = events(run_dir)
    assert counts(found, "sampling") == [(done, PROMPTS) for done in range(PROMPTS + 1)] * 2
    assert counts(found, "training") == []


def test_runs_given_one_cache_folder_share_their_entries_and_keep_none_in_their_own_folder(make_run, monkeypatch, tmp_path):
    shared = tmp_path / "shared-cache"
    first = make_run("first", training__max_steps=1, cache_dir=str(shared))
    assert run(first) == 0
    calls = [on_call(monkeypatch, name, ignore) for name in ("load_text_encoder", "encode_captions", "load_vae", "encode_images")]
    second = make_run("second", training__max_steps=1, cache_dir=str(shared))
    assert run(second) == 0
    assert calls == [[], [], [], []]
    assert (counts(events(second), "caching_text"), counts(events(second), "caching_latents")) == ([(0, 0)], [(0, 0)])
    assert len(list((shared / "text").glob("*.safetensors"))) == TEXTS
    assert len(list((shared / "latents").glob("*.safetensors"))) == len(IMAGES) * FLIPS
    assert not (first / "cache").exists() and not (second / "cache").exists()
