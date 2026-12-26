import json

from . import paths


def _path(run_id, name):
    return paths.run_folder(run_id) / name


def read(run_id, name, empty=dict):
    path = _path(run_id, name)
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else empty()


def write(run_id, name, notes):
    path = _path(run_id, name)
    staged = path.with_suffix(".tmp")
    staged.write_text(json.dumps(notes), encoding="utf-8")
    staged.replace(path)
