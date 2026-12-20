import json
import os
import subprocess
import sys
import threading

import pytest

import engine.protocol as protocol
from engine.errors import EngineError
from engine.protocol import (
    COMMANDS,
    EVENT_TYPES,
    PHASES,
    Control,
    EventReader,
    EventWriter,
    Heartbeat,
    read_state,
)

PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_KEYS = {"pid", "phase", "step", "updated_at"}


def strict_loads(text):
    def refuse(constant):
        raise ValueError(constant)

    return json.loads(text, parse_constant=refuse)


def test_the_protocol_names_its_event_types_phases_and_commands():
    assert EVENT_TYPES == ("started", "phase", "count", "progress", "sample", "checkpoint", "released", "warning", "error", "finished", "memory")
    assert PHASES == ("caching_text", "caching_latents", "training", "sampling", "exporting")
    assert COMMANDS == ("stop", "yield", "checkpoint", "sample", "periods")


def test_an_emitted_event_carries_its_type_a_utc_timestamp_and_its_fields(tmp_path):
    event = EventWriter(tmp_path).emit("progress", step=3, loss=0.25)
    assert event["type"] == "progress"
    assert event["ts"].endswith("Z")
    assert EventReader(tmp_path).read() == [event]
    assert (event["step"], event["loss"]) == (3, 0.25)


def test_a_reader_thread_polling_during_200_emits_sees_only_whole_events_in_order(tmp_path):
    writer = EventWriter(tmp_path)
    reader = EventReader(tmp_path)
    seen = []
    done = threading.Event()

    def poll():
        while not done.is_set():
            seen.extend(reader.read())
        seen.extend(reader.read())

    thread = threading.Thread(target=poll)
    thread.start()
    for step in range(200):
        writer.emit("progress", step=step, padding="x" * 500)
    done.set()
    thread.join()
    assert [event["step"] for event in seen] == list(range(200))
    assert all(event["type"] == "progress" for event in seen)


def test_two_writer_threads_produce_only_whole_lines(tmp_path):
    writer = EventWriter(tmp_path)

    def emit_many(name):
        for step in range(100):
            writer.emit("progress", step=step, writer=name, padding="y" * 300)

    threads = [threading.Thread(target=emit_many, args=(name,)) for name in ("a", "b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    events = EventReader(tmp_path).read()
    assert len(events) == 200
    for name in ("a", "b"):
        assert [event["step"] for event in events if event["writer"] == name] == list(range(100))


def test_a_partial_last_line_is_not_returned_until_it_is_completed(tmp_path):
    EventWriter(tmp_path).emit("started")
    path = tmp_path / "events.jsonl"
    with open(path, "ab") as handle:
        handle.write(b'{"type": "warning", "ts": "2026-01-01T00:00:00Z", "mes')
    reader = EventReader(tmp_path)
    assert [event["type"] for event in reader.read()] == ["started"]
    assert reader.read() == []
    with open(path, "ab") as handle:
        handle.write(b'sage": "late"}\n')
    assert reader.read() == [{"type": "warning", "ts": "2026-01-01T00:00:00Z", "message": "late"}]


def test_the_offset_survives_a_new_reader(tmp_path):
    writer = EventWriter(tmp_path)
    writer.emit("started")
    first = EventReader(tmp_path)
    assert len(first.read()) == 1
    writer.emit("finished", status="done")
    second = EventReader(tmp_path, offset=first.offset)
    assert [event["type"] for event in second.read()] == ["finished"]
    assert second.offset == (tmp_path / "events.jsonl").stat().st_size


def test_a_missing_event_file_reads_as_no_event(tmp_path):
    reader = EventReader(tmp_path)
    assert reader.read() == []
    assert reader.offset == 0


def test_a_complete_line_that_is_not_json_is_an_internal_error_naming_its_offset(tmp_path):
    EventWriter(tmp_path).emit("started")
    path = tmp_path / "events.jsonl"
    offset = path.stat().st_size
    with open(path, "ab") as handle:
        handle.write(b"not json\n")
    with pytest.raises(EngineError) as raised:
        EventReader(tmp_path).read()
    assert raised.value.error_class == "internal"
    assert str(offset) in raised.value.message


def test_an_unknown_event_type_is_refused(tmp_path):
    with pytest.raises(ValueError, match="unknown"):
        EventWriter(tmp_path).emit("exploded")
    assert EventReader(tmp_path).read() == []


@pytest.mark.parametrize("field", ["type", "ts"])
def test_a_field_named_like_a_reserved_key_is_refused(tmp_path, field):
    with pytest.raises(ValueError, match=field):
        EventWriter(tmp_path).emit("progress", **{field: "x"})
    assert EventReader(tmp_path).read() == []


def test_a_non_finite_float_field_is_written_as_null_and_the_line_is_strict_json(tmp_path):
    event = EventWriter(tmp_path).emit("progress", loss=float("nan"), grad=float("inf"), values=[1.0, float("-inf")])
    assert (event["loss"], event["grad"], event["values"]) == (None, None, [1.0, None])
    line = (tmp_path / "events.jsonl").read_text(encoding="utf-8")
    parsed = strict_loads(line)
    assert (parsed["loss"], parsed["grad"], parsed["values"]) == (None, None, [1.0, None])


def test_a_command_is_seen_once_and_in_priority_order(tmp_path):
    control = Control(tmp_path)
    control.request("checkpoint")
    control.request("stop")
    control.request("yield")
    assert list(control.poll()) == ["stop", "yield", "checkpoint"]
    assert control.poll() == {}
    control.request("yield")
    assert Control(tmp_path).poll() == {"yield": None}


def test_a_command_with_a_payload_is_read_back_with_it_and_a_plain_one_with_none(tmp_path):
    control = Control(tmp_path)
    control.request("sample", {"prompt": "a portrait"})
    control.request("periods", {"checkpoint_every": 3, "sample_every": 0})
    control.request("checkpoint")
    assert Control(tmp_path).poll() == {
        "checkpoint": None, "sample": {"prompt": "a portrait"}, "periods": {"checkpoint_every": 3, "sample_every": 0},
    }


def test_a_newer_payload_replaces_one_not_read_yet(tmp_path):
    control = Control(tmp_path)
    control.request("periods", {"checkpoint_every": 3})
    control.request("periods", {"checkpoint_every": 7})
    assert control.poll() == {"periods": {"checkpoint_every": 7}}


def test_a_payload_that_is_not_a_json_object_polls_as_an_empty_one(tmp_path):
    control = Control(tmp_path)
    control.request("checkpoint")
    (control.directory / "sample").write_text("[1, 2]", encoding="utf-8")
    (control.directory / "periods").write_text("[1, 2", encoding="utf-8")
    assert control.poll() == {"checkpoint": None, "sample": {}, "periods": {}}


def test_reading_a_command_leaves_no_file_behind_in_the_control_folder(tmp_path):
    control = Control(tmp_path)
    control.request("sample", {"prompt": "a portrait"})
    control.request("stop")
    control.poll()
    assert list(control.directory.iterdir()) == []


def test_an_unknown_command_is_refused(tmp_path):
    with pytest.raises(ValueError, match="unknown"):
        Control(tmp_path).request("pause")


def test_a_missing_control_directory_polls_as_no_command(tmp_path):
    assert Control(tmp_path).poll() == {}


def test_a_beat_writes_the_state_of_this_process(tmp_path):
    Heartbeat(tmp_path).beat("training", 12)
    state = read_state(tmp_path)
    assert set(state) == STATE_KEYS
    assert (state["pid"], state["phase"], state["step"]) == (os.getpid(), "training", 12)
    assert state["updated_at"].endswith("Z")


def test_a_missing_state_reads_as_none(tmp_path):
    assert read_state(tmp_path) is None


def test_200_beats_with_a_concurrent_reader_never_show_a_partial_state(tmp_path):
    heartbeat = Heartbeat(tmp_path)
    results = []
    done = threading.Event()

    def poll():
        while not done.is_set():
            results.append(read_state(tmp_path))

    thread = threading.Thread(target=poll)
    thread.start()
    for step in range(200):
        heartbeat.beat("training", step)
    done.set()
    thread.join()
    assert results
    assert all(result is None or set(result) == STATE_KEYS for result in results)
    assert read_state(tmp_path)["step"] == 199


def test_a_replace_refused_twice_then_allowed_still_lands_the_state(tmp_path, monkeypatch):
    real_replace = os.replace
    calls = []

    def flaky_replace(source, target):
        calls.append(target)
        if len(calls) <= 2:
            raise PermissionError("file is open")
        real_replace(source, target)

    monkeypatch.setattr(protocol.os, "replace", flaky_replace)
    monkeypatch.setattr(protocol.time, "sleep", lambda seconds: None)
    Heartbeat(tmp_path).beat("sampling", 7)
    assert len(calls) == 3
    assert read_state(tmp_path)["step"] == 7
    assert [path.name for path in tmp_path.iterdir()] == ["state.json"]


def test_a_replace_always_refused_lets_the_permission_error_out_after_bounded_retries(tmp_path, monkeypatch):
    calls = []
    slept = []

    def refuse(source, target):
        calls.append(target)
        raise PermissionError("file is open")

    monkeypatch.setattr(protocol.os, "replace", refuse)
    monkeypatch.setattr(protocol.time, "sleep", slept.append)
    with pytest.raises(PermissionError):
        Heartbeat(tmp_path).beat("training", 1)
    assert 1 < len(calls) < 100
    assert 0.5 <= sum(slept) <= 1.5
    assert list(tmp_path.iterdir()) == []


def test_importing_the_protocol_does_not_load_torch():
    script = (
        "import sys; "
        f"sys.path.insert(0, {PLUGIN_ROOT!r}); "
        "import engine.protocol, engine.errors; "
        "print('torch' in sys.modules)"
    )
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, check=True)
    assert result.stdout.strip() == "False"


def loss_lines(run_dir):
    return [json.loads(line) for line in (run_dir / protocol.LOSS_FILE).read_text(encoding="utf-8").splitlines()]


def loss_record(step, file="a.png"):
    return {"step": step, "file": file, "sigma": 0.5, "loss": 0.25}


def test_the_loss_log_appends_one_line_per_sample_beside_the_events(tmp_path):
    log = protocol.LossLog(tmp_path)
    log.start(None)
    log.write([loss_record(1), loss_record(1, "b.png")])
    log.write([loss_record(2)])

    assert loss_lines(tmp_path) == [loss_record(1), loss_record(1, "b.png"), loss_record(2)]
    assert not (tmp_path / protocol.EVENTS_FILE).exists()


def test_a_fresh_start_empties_the_loss_log(tmp_path):
    (tmp_path / protocol.LOSS_FILE).write_text(json.dumps(loss_record(5)) + "\n", encoding="utf-8")

    protocol.LossLog(tmp_path).start(None)

    assert loss_lines(tmp_path) == []


def test_a_resume_keeps_the_samples_up_to_the_resumed_step_and_drops_later_and_torn_lines(tmp_path):
    lines = [json.dumps(loss_record(1)), "not json", "[1]"] + [json.dumps(loss_record(step)) for step in (2, 3, 4)] + ['{"step": 2, "fi']
    (tmp_path / protocol.LOSS_FILE).write_text("\n".join(lines), encoding="utf-8")

    protocol.LossLog(tmp_path).start(2)

    assert loss_lines(tmp_path) == [loss_record(1), loss_record(2)]


def test_a_resume_without_a_loss_log_starts_an_empty_one(tmp_path):
    protocol.LossLog(tmp_path).start(3)

    assert loss_lines(tmp_path) == []
