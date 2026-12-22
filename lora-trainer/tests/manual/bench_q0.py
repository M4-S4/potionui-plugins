import argparse
import itertools
import json
import statistics
import sys
from pathlib import Path

from .identity_score import centroid, faces_of, load, scores

EXIT_PASSED, EXIT_FAILED, EXIT_UNUSABLE = 0, 1, 2
UNUSABLE_ERRORS = (OSError, ValueError, KeyError, TypeError)
SETS = ("identity", "leak", "other")
TARGETS = {"identity": 1, "leak": -1, "other": -1, "diversity": 1}


def lines(path):
    return [line.strip() for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def plan(prompts, others, trigger):
    marker = f"{trigger} "
    if not all(marker in prompt for prompt in prompts):
        raise ValueError(f"every identity prompt must hold the trigger word {trigger!r} followed by a space")
    return {
        "identity": [{"prompt": prompt, "seed": seed} for seed, prompt in enumerate(prompts, 1)],
        "leak": [{"prompt": prompt.replace(marker, "", 1), "seed": seed} for seed, prompt in enumerate(prompts, 1)],
        "other": [{"prompt": prompt, "seed": seed} for seed, prompt in enumerate(others, 1)],
    }


def summary(values):
    return {
        "mean": statistics.fmean(values) if values else None,
        "std": statistics.stdev(values) if len(values) > 1 else None,
        "count": len(values),
    }


def diversity(vectors):
    return [1 - scores([left], right)[0] for left, right in itertools.combinations(vectors, 2)]


def measure(reference_file, sets, images_file, seconds_per_step):
    reference = centroid(faces_of(reference_file))
    result = {name: {**summary(scores(faces_of(path), reference)), "images": len(load(path))} for name, path in sets.items()}
    if images_file is not None:
        result["diversity"] = summary(diversity([entry["vector"] for entry in load(images_file) if entry["vector"] is not None]))
    if seconds_per_step is not None:
        result["seconds_per_step"] = seconds_per_step
    return result


def decide(reference, candidate, target, sigmas_drop=1.0, sigmas_gain=2.0, cost_limit=0.2):
    sigma = reference["identity"]["std"]
    spread = reference[target]["std"]
    drop = reference["identity"]["mean"] - candidate["identity"]["mean"]
    gain = TARGETS[target] * (candidate[target]["mean"] - reference[target]["mean"])
    cost = candidate["seconds_per_step"] / reference["seconds_per_step"] - 1
    checks = {
        "identity_kept": drop <= sigmas_drop * sigma,
        "target_better": gain >= sigmas_gain * spread,
        "cost_ok": cost < cost_limit,
    }
    return {
        "target": target, "identity_drop": drop, "identity_sigma": sigma, "target_gain": gain, "target_sigma": spread,
        "cost": cost, **checks, "default": all(checks.values()),
    }


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def run_plan(args):
    result = plan(lines(args.prompts), lines(args.others), args.trigger)
    Path(args.out).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"out": args.out, **{name: len(entries) for name, entries in result.items()}}))
    return EXIT_PASSED


def run_measure(args):
    sets = {name: getattr(args, name) for name in SETS if getattr(args, name) is not None}
    if "identity" not in sets:
        raise ValueError("--identity is needed")
    result = measure(args.reference, sets, args.images, args.seconds_per_step)
    Path(args.out).write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result))
    return EXIT_PASSED


def run_decide(args):
    result = decide(read(args.reference), read(args.candidate), args.target)
    print(json.dumps(result))
    return EXIT_PASSED if result["default"] else EXIT_FAILED


def parser():
    root = argparse.ArgumentParser()
    commands = root.add_subparsers(dest="command", required=True)
    planned = commands.add_parser("plan")
    planned.add_argument("--prompts", required=True)
    planned.add_argument("--others", required=True)
    planned.add_argument("--trigger", required=True)
    planned.add_argument("--out", required=True)
    planned.set_defaults(run=run_plan)
    measured = commands.add_parser("measure")
    measured.add_argument("--reference", required=True)
    for name in SETS:
        measured.add_argument(f"--{name}")
    measured.add_argument("--images")
    measured.add_argument("--seconds-per-step", type=float)
    measured.add_argument("--out", required=True)
    measured.set_defaults(run=run_measure)
    decided = commands.add_parser("decide")
    decided.add_argument("--reference", required=True)
    decided.add_argument("--candidate", required=True)
    decided.add_argument("--target", choices=sorted(TARGETS), required=True)
    decided.set_defaults(run=run_decide)
    return root


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        return args.run(args)
    except UNUSABLE_ERRORS as error:
        print(f"unusable input: {error}", file=sys.stderr)
        return EXIT_UNUSABLE


if __name__ == "__main__":
    raise SystemExit(main())
