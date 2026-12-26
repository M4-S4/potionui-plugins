from pathlib import Path

from . import access
from .errors import Conflict, Invalid

DENOISER = "denoiser"
TEXT_ENCODER = "text_encoder"
VAE = "vae"
ROLES = {DENOISER: "diffusion_model", TEXT_ENCODER: "text_encoder", VAE: "vae"}
SINGLE_FILE = "checkpoint"
LABELS = {DENOISER: "diffusion model", TEXT_ENCODER: "text encoder", VAE: "VAE"}
NOT_AVAILABLE = "model_not_available"
LORA = "lora"
HOLDS_ALL = "This base model file already holds its text encoder and its VAE. Choose it alone."
NEEDS_OTHERS = "This base model file needs a text encoder and a VAE. Choose one of each."
HASH_PENDING = ("model_hash_pending", "The server has not finished hashing this model file yet. Try again in a moment.")


def _unavailable(role):
    return Invalid(NOT_AVAILABLE, f"The {LABELS[role]} you chose is not available.", items=[role])


def _check_request(models):
    if not isinstance(models, dict) or set(models) not in (set(ROLES), {DENOISER}) or not all(
        isinstance(model_id, str) and model_id for model_id in models.values()
    ):
        raise Invalid("invalid_models", f"Choose one model for each of: {', '.join(LABELS.values())}.")


def alone(models):
    return set(models) == {DENOISER}


def _mismatch(role, found, wanted):
    if role == DENOISER and found == SINGLE_FILE:
        return HOLDS_ALL
    if wanted == SINGLE_FILE and found == ROLES[DENOISER]:
        return NEEDS_OTHERS
    return f"The model chosen as {LABELS[role]} is not a {LABELS[role]}."


def _present(model_id):
    from src.plugin_api import models

    try:
        path = Path(models.resolve_model_file(model_id))
    except (models.ModelFileUnavailable, models.ModelNotFoundException):
        return None, None
    record = models.model_for_path(str(path), admin=True)
    if record is None or record["id"] != model_id or not path.is_file():
        return None, None
    return path, record


def file_name(model_id):
    path, _ = _present(model_id) if model_id else (None, None)
    return path.name if path is not None else None


def file_facts(model_id):
    path, _ = _present(model_id)
    return {"file": path.name, "file_size": path.stat().st_size} if path is not None else {"file": None, "file_size": None}


def _one(role, model_id, visible, wanted):
    if visible is not None and model_id not in visible:
        raise _unavailable(role)
    path, record = _present(model_id)
    if path is None:
        raise _unavailable(role)
    if record["model_type"] != wanted:
        raise Invalid("wrong_model_type", _mismatch(role, record["model_type"], wanted), items=[role])
    if not record["sha256"]:
        raise Conflict(*HASH_PENDING)
    return {"model_id": model_id, "sha256": record["sha256"], "path": path}


def _visible(user):
    from src.plugin_api.models import visible_model_ids

    return None if access.is_admin(user) else set(visible_model_ids(user.id))


def resolve(user, models) -> dict:
    _check_request(models)
    visible = _visible(user)
    if alone(models):
        found = _one(DENOISER, models[DENOISER], visible, SINGLE_FILE)
        return {role: dict(found) for role in ROLES}
    return {role: _one(role, models[role], visible, wanted) for role, wanted in ROLES.items()}


def _reachable(user, model_ids):
    visible = _visible(user)
    for model_id in model_ids:
        if visible is None or model_id in visible:
            path, record = _present(model_id)
            if path is not None:
                yield model_id, path, record


def denoisers(user, model_ids) -> list:
    return [
        (model_id, path, record["model_type"] == SINGLE_FILE) for model_id, path, record in _reachable(user, model_ids)
        if record["model_type"] in (ROLES[DENOISER], SINGLE_FILE)
    ]


def hashes(user, role, model_ids) -> list:
    return [
        (model_id, record["sha256"].lower()) for model_id, _path, record in _reachable(user, model_ids)
        if record["model_type"] == ROLES[role] and record["sha256"]
    ]


def _with_sha256(sha256, model_type):
    from src.plugin_api import models

    record = models.model_for_sha256(sha256, admin=True)
    if record is None or record["model_type"] != model_type:
        return None
    path, present = _present(record["id"])
    return None if path is None or present["sha256"] != sha256 else record["id"]


def speed_lora(sha256):
    model_id = _with_sha256(sha256, LORA)
    return None if model_id is None else {"model_id": model_id, "sha256": sha256}


def denoiser_with(user, sha256):
    model_id = _with_sha256(sha256, ROLES[DENOISER])
    visible = _visible(user)
    return model_id if visible is None or model_id in visible else None


def locate(model_id, sha256) -> Path:
    path, record = _present(model_id)
    if path is None:
        raise Invalid(NOT_AVAILABLE, "A base model file of this run is no longer available.")
    if record["sha256"] and record["sha256"] != sha256:
        raise Invalid("model_changed", "A base model file of this run is no longer the file the run was created with.")
    return path
