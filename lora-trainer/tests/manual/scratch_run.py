import argparse
import json
import sys
from pathlib import Path

import yaml

CONFIG_FILE = "config.yaml"
CHECKPOINTS_DIR = "checkpoints"
EXIT_OK, EXIT_UNUSABLE = 0, 2
UNUSABLE_ERRORS = (OSError, ValueError, KeyError, TypeError, yaml.YAMLError)


def setting(text):
    key, sign, value = text.partition("=")
    if not sign or not key:
        raise argparse.ArgumentTypeError(f"expected key=value, got {text!r}")
    try:
        return key.split("."), json.loads(value)
    except json.JSONDecodeError as error:
        raise argparse.ArgumentTypeError(f"{key}: the value is not JSON ({error})") from error


def edited(config, settings):
    for path, value in settings:
        node = config
        for name in path[:-1]:
            node = node[name]
        if not isinstance(node, dict):
            raise TypeError(f"{'.'.join(path[:-1])} is not a section")
        node[path[-1]] = value
    return config


def build(source, target, settings, link_checkpoints):
    source, target = Path(source), Path(target)
    config = edited(yaml.safe_load((source / CONFIG_FILE).read_text(encoding="utf-8")), settings)
    target.mkdir(parents=True, exist_ok=False)
    (target / CONFIG_FILE).write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    if link_checkpoints:
        (target / CHECKPOINTS_DIR).symlink_to((source / CHECKPOINTS_DIR).absolute(), target_is_directory=True)
    print(json.dumps({"run_dir": str(target), "set": [".".join(path) for path, _ in settings], "checkpoints": link_checkpoints}))
    return EXIT_OK


def parser():
    root = argparse.ArgumentParser()
    root.add_argument("--from", dest="source", required=True)
    root.add_argument("--to", dest="target", required=True)
    root.add_argument("--set", dest="settings", type=setting, action="append", default=[])
    root.add_argument("--link-checkpoints", action="store_true")
    return root


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        return build(args.source, args.target, args.settings, args.link_checkpoints)
    except UNUSABLE_ERRORS as error:
        print(f"unusable input: {error}", file=sys.stderr)
        return EXIT_UNUSABLE


if __name__ == "__main__":
    raise SystemExit(main())
