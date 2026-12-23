from pathlib import Path

from . import access
from .errors import Conflict, Invalid

DENOISER = "denoiser"
TEXT_ENCODER = "text_encoder"
VAE = "vae"
ROLES = {DENOISER: "diffusion_model", TEXT_ENCODER: "text_encoder", VAE: "vae"}
LABELS = {DENOISER: "diffusion model", TEXT_ENCODER: "text encoder", VAE: "VAE"}
NOT_AVAILABLE = "model_not_available"
LORA = "lora"
HASH_PENDING = ("model_hash_pending", "The server has not finished hashing this model file yet. Try again in a moment.")


def _unavailable(role):
    return Invalid(NOT_AVAILABLE, f"The {LABELS[role]} you chose is not available.", items=[role])


def _check_request(models):
    if not isinstance(models, dict) or set(models) != set(ROLES) or not all(
        isinstance(model_id, str) and model_id for model_id in models.values()
    ):
        raise Invalid("invalid_models", f"Choose one model for each of: {', '.join(LABELS.values())}.")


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


def _one(role, model_id, visible):
    if visible is not None and model_id not in visible:
        raise _unavailable(role)
    path, record = _present(model_id)
    if path is None:
        raise _unavailable(role)
    if record["model_type"] != ROLES[role]:
        raise Invalid("wrong_model_type", f"The model chosen as {LABELS[role]} is not a {LABELS[role]}.", items=[role])
    if not record["sha256"]:
        raise Conflict(*HASH_PENDING)
    return {"model_id": model_id, "sha256": record["sha256"], "path": path}


def _visible(user):
    from src.plugin_api.models import visible_model_ids

    return None if access.is_admin(user) else set(visible_model_ids(user.id))


def resolve(user, models) -> dict:
    _check_request(models)
    visible = _visible(user)
    return {role: _one(role, models[role], visible) for role in ROLES}


def denoisers(user, model_ids) -> list:
    visible = _visible(user)
    found = []
    for model_id in model_ids:
        if visible is not None and model_id not in visible:
            continue
        path, record = _present(model_id)
        if path is not None and record["model_type"] == ROLES[DENOISER]:
            found.append((model_id, path))
    return found


def hashes(user, role, model_ids) -> list:
    visible = _visible(user)
    found = []
    for model_id in model_ids:
        if visible is not None and model_id not in visible:
            continue
        path, record = _present(model_id)
        if path is not None and record["model_type"] == ROLES[role] and record["sha256"]:
            found.append((model_id, record["sha256"].lower()))
    return found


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
