import importlib
import time

from test_lora_trainer_moss_io import caption_encoder, vae_file  # noqa: F401
from test_lora_trainer_support import engine  # noqa: F401
from test_lora_trainer_tiny_run import (
    cache_files, checkpoint_steps, denoiser_128, events, finished, make_run, of_type, on_call, on_progress, request, run,  # noqa: F401
)

PATIENCE_S = 5.0
POLL_S = 0.05


def kinds(found, *types):
    return [(event["type"], event.get("step")) for event in found if event["type"] in types]


def test_a_checkpoint_command_writes_a_checkpoint_after_the_current_step_and_the_run_goes_on(make_run, monkeypatch):
    run_dir = make_run(training__max_steps=6)
    on_progress(monkeypatch, 2, request(run_dir, "checkpoint"))
    assert run(run_dir) == 0
    assert kinds(events(run_dir), "progress", "checkpoint")[1:4] == [("progress", 2), ("checkpoint", 2), ("progress", 3)]
    assert checkpoint_steps(run_dir) == [2, 5, 6]
    assert (finished(run_dir)["status"], finished(run_dir)["step"]) == ("done", 6)


def test_a_stop_command_checkpoints_the_current_step_and_finishes_stopped(make_run, monkeypatch):
    run_dir = make_run(training__max_steps=8)
    on_progress(monkeypatch, 3, request(run_dir, "stop"))
    assert run(run_dir) == 0
    assert kinds(events(run_dir), "progress", "checkpoint", "finished")[-3:] == [("progress", 3), ("checkpoint", 3), ("finished", 3)]
    assert finished(run_dir)["status"] == "stopped"
    assert checkpoint_steps(run_dir) == [3]


def test_a_stop_right_after_a_periodic_checkpoint_writes_no_second_one_for_the_same_step(make_run, monkeypatch):
    run_dir = make_run(training__max_steps=8)
    on_progress(monkeypatch, 5, request(run_dir, "stop"))
    assert run(run_dir) == 0
    assert [event["step"] for event in of_type(events(run_dir), "checkpoint")] == [5]
    assert (finished(run_dir)["status"], finished(run_dir)["step"]) == ("stopped", 5)


def test_a_yield_command_checkpoints_releases_the_models_and_finishes_yielded(make_run, monkeypatch):
    run_dir = make_run(training__max_steps=8)
    on_progress(monkeypatch, 2, request(run_dir, "yield"))
    assert run(run_dir) == 0
    assert [event["type"] for event in events(run_dir)][-4:] == ["progress", "checkpoint", "released", "finished"]
    assert (finished(run_dir)["status"], finished(run_dir)["step"]) == ("yielded", 2)


def test_a_stop_during_latent_caching_ends_the_run_without_checkpoint_and_keeps_the_caches_written(make_run, monkeypatch):
    run_dir = make_run()
    calls = on_call(monkeypatch, "encode_images", lambda count: count == 2 and request(run_dir, "stop")())
    assert run(run_dir) == 0
    assert len(calls) == 2
    assert [event["phase"] for event in of_type(events(run_dir), "phase")] == ["caching_text", "caching_latents"]
    assert (finished(run_dir)["status"], finished(run_dir)["step"]) == ("stopped", 0)
    assert not (run_dir / "checkpoints").exists()
    assert len(cache_files(run_dir, "latents")) == 2
    assert len(cache_files(run_dir, "text")) > 0


def test_a_yield_during_text_caching_releases_and_finishes_yielded(make_run, monkeypatch):
    run_dir = make_run()
    on_call(monkeypatch, "encode_captions", lambda count: count == 1 and request(run_dir, "yield")())
    assert run(run_dir) == 0
    assert [event["type"] for event in events(run_dir)][-2:] == ["released", "finished"]
    assert finished(run_dir)["status"] == "yielded"
    assert len(cache_files(run_dir, "text")) == 1


def test_a_checkpoint_command_before_any_training_step_gives_a_warning_and_no_checkpoint(make_run, monkeypatch):
    run_dir = make_run(training__max_steps=1)
    on_call(monkeypatch, "encode_images", lambda count: count == 1 and request(run_dir, "checkpoint")())
    assert run(run_dir) == 0
    assert len(of_type(events(run_dir), "warning")) == 1
    assert checkpoint_steps(run_dir) == [1]


def test_the_heartbeat_keeps_updating_the_state_file_during_a_slow_phase(make_run, monkeypatch):
    run_dir = make_run(training__max_steps=1)
    protocol = importlib.import_module("engine.protocol")
    seen = []

    def slow(count):
        if count == 1:
            first = protocol.read_state(run_dir)["updated_at"]
            deadline = time.monotonic() + PATIENCE_S
            while protocol.read_state(run_dir)["updated_at"] == first and time.monotonic() < deadline:
                time.sleep(POLL_S)
            seen.append(protocol.read_state(run_dir))
            seen.append(first)

    on_call(monkeypatch, "encode_images", slow)
    assert run(run_dir) == 0
    state, first = seen
    assert state["updated_at"] > first
    assert (state["phase"], state["step"]) == ("caching_latents", 0)


def test_the_state_file_shows_the_last_step_once_the_run_has_ended(make_run):
    run_dir = make_run(training__max_steps=6)
    assert run(run_dir) == 0
    state = importlib.import_module("engine.protocol").read_state(run_dir)
    assert (state["phase"], state["step"]) == ("training", 6)


def on_sample(monkeypatch, step, action):
    writer = importlib.import_module("engine.protocol").EventWriter
    emit = writer.emit

    def hooked(self, event_type, **fields):
        event = emit(self, event_type, **fields)
        if event_type == "sample" and fields["step"] == step and fields.get("prompt_index") == 0:
            action()
        return event

    monkeypatch.setattr(writer, "emit", hooked)


def test_a_yield_between_two_samples_ends_the_pass_at_once_checkpoints_the_step_and_finishes_yielded(make_run, monkeypatch):
    run_dir = make_run(training__max_steps=6, samples__every_steps=3)
    on_sample(monkeypatch, 3, request(run_dir, "yield"))
    assert run(run_dir) == 0
    found = events(run_dir)
    assert [(event["step"], event["prompt_index"]) for event in of_type(found, "sample")] == [(0, 0), (0, 1), (3, 0)]
    assert [event["type"] for event in found][-5:] == ["sample", "count", "checkpoint", "released", "finished"]
    assert (finished(run_dir)["status"], finished(run_dir)["step"]) == ("yielded", 3)
    assert checkpoint_steps(run_dir) == [3]


def test_a_stop_between_two_samples_of_the_first_pass_ends_stopped_with_no_checkpoint(make_run, monkeypatch):
    run_dir = make_run(training__max_steps=6, samples__every_steps=3)
    on_sample(monkeypatch, 0, request(run_dir, "stop"))
    assert run(run_dir) == 0
    assert [event["step"] for event in of_type(events(run_dir), "sample")] == [0]
    assert (finished(run_dir)["status"], finished(run_dir)["step"]) == ("stopped", 0)
    assert not (run_dir / "checkpoints").exists()


def test_a_checkpoint_command_sent_during_a_sample_pass_waits_for_the_pass_and_is_not_lost(make_run, monkeypatch):
    run_dir = make_run(training__max_steps=6, samples__every_steps=3)
    on_sample(monkeypatch, 3, request(run_dir, "checkpoint"))
    assert run(run_dir) == 0
    assert [event["step"] for event in of_type(events(run_dir), "sample")] == [0, 0, 3, 3, 6, 6]
    assert checkpoint_steps(run_dir) == [3, 5, 6]
    assert finished(run_dir)["status"] == "done"


def test_a_yield_asked_before_a_sample_pass_ends_it_inside_the_first_image_with_no_image_written(make_run, monkeypatch):
    run_dir = make_run(training__max_steps=6, samples__every_steps=3)
    on_progress(monkeypatch, 3, request(run_dir, "yield"))
    assert run(run_dir) == 0
    assert [event["step"] for event in of_type(events(run_dir), "sample")] == [0, 0]
    assert not list((run_dir / "samples").glob("step-00000003-*"))
    assert (finished(run_dir)["status"], finished(run_dir)["step"]) == ("yielded", 3)
    assert checkpoint_steps(run_dir) == [3]


def test_only_the_sample_passes_read_the_commands_from_inside_the_denoiser(make_run, monkeypatch):
    run_dir = make_run(training__max_steps=6, samples__every_steps=3)
    protocol = importlib.import_module("engine.protocol")
    phase, inside = ["none"], []
    emit, poll = protocol.EventWriter.emit, protocol.Control.poll

    def track(self, event_type, **fields):
        if event_type == "phase":
            phase[0] = fields["phase"]
        return emit(self, event_type, **fields)

    def spy(self, *args):
        if args:
            inside.append(phase[0])
        return poll(self, *args)

    monkeypatch.setattr(protocol.EventWriter, "emit", track)
    monkeypatch.setattr(protocol.Control, "poll", spy)
    assert run(run_dir) == 0
    assert inside and set(inside) == {"sampling"}
