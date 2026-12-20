import argparse
import json
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path

DEFAULT_SAMPLER = "nvidia-smi --query-gpu=timestamp,memory.used,memory.total --format=csv,noheader,nounits --loop=1"
CSV_HEADER = "timestamp,used_mib,total_mib"
MIB_PER_GB = 1024
STDERR_FD = 2
POLL_SECONDS = 0.02
STOP_SECONDS = 5
EXIT_UNUSABLE = 2
UNUSABLE_ERRORS = (OSError, RuntimeError)


def parse(line):
    parts = [part.strip() for part in line.split(",")]
    if len(parts) != 3 or not parts[0]:
        return None
    try:
        return parts[0], int(parts[1]), int(parts[2])
    except ValueError:
        return None


def summary(samples):
    if not samples:
        return {"samples": 0, "first_mib": None, "peak_mib": None, "last_mib": None, "total_mib": None, "peak_at": None, "peak_gb": None, "headroom_gb": None}
    peak_at, peak, total = max(samples, key=lambda sample: sample[1])
    return {
        "samples": len(samples),
        "first_mib": samples[0][1],
        "peak_mib": peak,
        "last_mib": samples[-1][1],
        "total_mib": total,
        "peak_at": peak_at,
        "peak_gb": round(peak / MIB_PER_GB, 3),
        "headroom_gb": round((total - peak) / MIB_PER_GB, 3),
    }


def stop(process):
    process.terminate()
    try:
        process.wait(STOP_SECONDS)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def follow(sampler, command, out_path, settle_seconds=1.0, start_timeout=10.0):
    process = subprocess.Popen(sampler, stdout=subprocess.PIPE, text=True)
    samples = []
    first = threading.Event()
    with Path(out_path).open("w", encoding="utf-8") as log:

        def record(row):
            log.write(row + "\n")
            log.flush()

        def pump():
            for line in process.stdout:
                sample = parse(line)
                if sample:
                    samples.append(sample)
                    record(",".join(str(value) for value in sample))
                    first.set()

        record(CSV_HEADER)
        reader = threading.Thread(target=pump, daemon=True)
        reader.start()
        try:
            deadline = time.monotonic() + start_timeout
            while not first.wait(POLL_SECONDS):
                if process.poll() is not None and not reader.is_alive():
                    raise RuntimeError("the sampler exited without a sample")
                if time.monotonic() > deadline:
                    raise RuntimeError("the sampler produced no sample in time")
            code = subprocess.run(command, stdout=STDERR_FD).returncode
            time.sleep(settle_seconds)
        finally:
            stop(process)
            reader.join()
    return code, list(samples)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--sampler", default=DEFAULT_SAMPLER)
    parser.add_argument("--settle", type=float, default=1.0)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("a command to run is required after --")
    try:
        code, samples = follow(shlex.split(args.sampler), command, args.out, args.settle)
    except UNUSABLE_ERRORS as error:
        print(f"cannot record: {error}", file=sys.stderr)
        return EXIT_UNUSABLE
    print(json.dumps({**summary(samples), "exit_code": code}))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
