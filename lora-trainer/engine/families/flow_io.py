from pathlib import Path

import torch

from ..errors import EngineError
from . import headers

DENOISER = "diffusion model"
TEXT_ENCODER = "text encoder"
AUTOENCODER = "autoencoder"
VISION_PART = "visual."
CONTEXT = "context"
RGB = 3
SIDE_MULTIPLE = 16
FLUX2_AUTOENCODER = "flux2_ae"
FLUX2_LATENT_CHANNELS = 32


def attribute(owner, attribute, component):
    if not hasattr(owner, attribute):
        raise EngineError(
            "core_contract",
            f"the {component} loaded by the core has no attribute {attribute!r}",
            {"component": component, "attribute": attribute},
        )
    return getattr(owner, attribute)


def load(path, kind):
    from src.plugin_api.native import load_native_component

    return load_native_component(path, kind)


def load_denoiser(path):
    module = attribute(load(path, "diffusion_model"), "module", DENOISER)
    attribute(module, "compute_dtype", DENOISER)
    return module


def _load_text_encoder(path, variant):
    from src.plugin_api.native import NativeEngineLoader

    return NativeEngineLoader(device="cpu").load(path, "text_encoder", te_variant=variant)


def _wrong_text_encoder(path, family, needed, role=None):
    name = Path(path).name
    return EngineError(
        "weights", f"{name} is not the {family} text encoder; {family} training needs the {needed}", {"file": name, "role": role},
    )


def _of_role(path, loaded, role, family, needed, width=None):
    encoder = attribute(loaded, "module", TEXT_ENCODER)
    attribute(encoder, "encode", TEXT_ENCODER)
    found = attribute(encoder, "role", TEXT_ENCODER)
    if found != role or (width is not None and encoder.module.cfg.hidden_size != width):
        raise _wrong_text_encoder(path, family, needed, found)
    return encoder


def load_detected_text_encoder(path, role, family, needed):
    return _of_role(path, load(path, "text_encoder"), role, family, needed)


def load_text_encoder(path, variant, role, width, family, needed):
    return _of_role(path, _load_text_encoder(path, variant), role, family, needed, width)


def require_vision_part(path, family, needed):
    def refuse(name, reason):
        return EngineError("weights", f"{name} {reason}; {family} training needs the {needed}", {"file": name})

    if not any(VISION_PART in key for key in headers.read_header(path, refuse)):
        raise _wrong_text_encoder(path, family, needed)


def open_vae(path):
    loaded = load(path, "vae")
    module = attribute(loaded, "module", AUTOENCODER)
    attribute(loaded, "compute_dtype", AUTOENCODER)
    return loaded, module


def wrong_vae(path, family, needed, **detail):
    name = Path(path).name
    return EngineError(
        "weights", f"{name} is not the autoencoder of {family}; {family} training needs {needed} autoencoder file", {"file": name, **detail},
    )


def usable_vae(loaded, *methods):
    for name in methods:
        attribute(loaded.module, name, AUTOENCODER)
    return loaded if torch.cuda.is_available() else widen(loaded)


def load_vae(path, family, kind=FLUX2_AUTOENCODER, channels=FLUX2_LATENT_CHANNELS):
    loaded, module = open_vae(path)
    attribute(module, "encode", AUTOENCODER)
    attribute(module, "decode", AUTOENCODER)
    found = attribute(module, "vae_type", AUTOENCODER)
    if found != kind:
        raise wrong_vae(path, family, f"its {channels}-channel", vae_type=found)
    return usable_vae(loaded)


def widen(vae):
    vae.module.float()
    vae.compute_dtype = torch.float32
    return vae


def move(component, device):
    placed = component if hasattr(component, "to") else attribute(component, "module", AUTOENCODER)
    placed.to(device)
    return component


def encoded(encoder, text, *names):
    result = encoder.encode([text])
    for name in names:
        if name not in result:
            raise EngineError(
                "core_contract", f"the {TEXT_ENCODER} loaded by the core returned no {name!r}",
                {"component": TEXT_ENCODER, "attribute": name},
            )
    return result


def encode_captions(encoder, texts):
    rows = []
    for text in texts:
        result = encoded(encoder, text, CONTEXT)
        row = result[CONTEXT][0]
        given = result.get("attention_mask")
        valid = torch.ones(row.shape[0], dtype=torch.bool, device=row.device) if given is None else given[0].bool()
        rows.append((row, valid))
    length = max(row.shape[0] for row, _ in rows)
    first = rows[0][0]
    context = torch.zeros((len(rows), length, *first.shape[1:]), dtype=first.dtype, device=first.device)
    mask = torch.zeros((len(rows), length), dtype=torch.bool, device=first.device)
    for index, (row, valid) in enumerate(rows):
        context[index, : row.shape[0]] = row
        mask[index, : row.shape[0]] = valid
    return context, mask


def check_pixels(pixels, multiple):
    shape = list(pixels.shape)
    if pixels.ndim != 4 or shape[1] != RGB or shape[2] % multiple or shape[3] % multiple:
        raise EngineError(
            "internal", f"pixels must be [batch, {RGB}, height, width] with sides in multiples of {multiple}, got {shape}",
            {"shape": shape},
        )


def placed_like(vae, tensor):
    return tensor.to(device=next(vae.module.parameters()).device, dtype=vae.compute_dtype)


def encode_images(vae, pixels):
    check_pixels(pixels, SIDE_MULTIPLE)
    with torch.no_grad():
        return vae.module.encode(placed_like(vae, pixels))


def decode(vae, latents):
    with torch.no_grad():
        return vae.module.decode(placed_like(vae, latents)).float().clamp(-1.0, 1.0)
