import importlib.util
from pathlib import Path

import torch
from torch.nn.functional import pad

from ..config import BF16
from ..errors import EngineError
from . import headers
from .moss_image_io import RGB

CORE_PACKAGE = "src"
PIPELINE_CONFIG = "pipelines/pipes/checkpoint_loader/sdxl/assets/sdxl_base_pipeline_config"
DENOISER_PREFIX = "model.diffusion_model."
AUTOENCODER_KEY = "first_stage_model.decoder.conv_in.weight"
TEXT_ENCODER_KEYS = (
    "conditioner.embedders.0.transformer.text_model.embeddings.token_embedding.weight",
    "conditioner.embedders.1.model.token_embedding.weight",
)
INPUT_KEY = "input_blocks.0.0.weight"
SIZE_KEY = "label_emb.0.0.weight"
SIZE_WIDTH = 2816
LATENT_CHANNELS = 4
PREDICTION_KEYS = ("v_pred", "edm_mean", "edm_vpred.sigma_max")
FILE_FORMATS = {"F32": "fp32", "F16": "fp16", "BF16": BF16}
STAGES = (
    ("input_blocks.4.1", "down_blocks.1.attentions.0", 2),
    ("input_blocks.5.1", "down_blocks.1.attentions.1", 2),
    ("input_blocks.7.1", "down_blocks.2.attentions.0", 10),
    ("input_blocks.8.1", "down_blocks.2.attentions.1", 10),
    ("middle_block.1", "mid_block.attentions.0", 10),
    ("output_blocks.0.1", "up_blocks.0.attentions.0", 10),
    ("output_blocks.1.1", "up_blocks.0.attentions.1", 10),
    ("output_blocks.2.1", "up_blocks.0.attentions.2", 10),
    ("output_blocks.3.1", "up_blocks.1.attentions.0", 2),
    ("output_blocks.4.1", "up_blocks.1.attentions.1", 2),
    ("output_blocks.5.1", "up_blocks.1.attentions.2", 2),
)
BLOCKS = "transformer_blocks"
ENDS = ("proj_in", "proj_out")
PROJECTIONS = (
    *((attention, name) for attention in ("attn1", "attn2") for name in ("to_q", "to_k", "to_v")),
    *((f"{attention}.to_out", "0") for attention in ("attn1", "attn2")),
    ("ff.net.0", "proj"), ("ff.net", "2"),
)
CONTEXT_WIDTH = 2048
POOLED_WIDTH = 1280
TEXT_LAYER = -2
CHUNK = 75
SIDE_MULTIPLE = 8
NEEDED = "SDXL training needs a whole SDXL checkpoint in safetensors format, with its two text encoders and its autoencoder"


def _refuse(name, reason):
    return EngineError("weights", f"{name} {reason}; {NEEDED}", {"file": name})


def _shape(tensors, key):
    return tensors.get(key, {}).get("shape")


def _checked(path):
    name = Path(path).name
    tensors = headers.read_header(path, _refuse)
    unet = {key[len(DENOISER_PREFIX):]: entry for key, entry in tensors.items() if key.startswith(DENOISER_PREFIX)}
    entry, size = _shape(unet, INPUT_KEY), _shape(unet, SIZE_KEY)
    if not entry or not size or size[-1] != SIZE_WIDTH:
        raise _refuse(name, "is not an SDXL Base checkpoint")
    if entry[1] != LATENT_CHANNELS:
        raise _refuse(name, "is an inpainting or editing model")
    if any(key in tensors for key in PREDICTION_KEYS):
        raise _refuse(name, "predicts something else than the noise, which this training does not support")
    for part, keys in (("text encoders", TEXT_ENCODER_KEYS), ("autoencoder", (AUTOENCODER_KEY,))):
        if not all(key in tensors for key in keys):
            raise _refuse(name, f"does not hold the {part}")
    for stage, _place, depth in STAGES:
        found = headers.count_blocks(name, unet, f"{stage}.{BLOCKS}.", stage, _refuse)
        if found != depth:
            raise _refuse(name, f"has {found} transformer blocks in {stage} instead of {depth}")
    return name, unet


def accepts(path):
    _checked(path)


def denoiser_bytes(path):
    _name, unet = _checked(path)
    return sum(end - start for start, end in (entry["data_offsets"] for entry in unet.values()))


def _stage_keys(depth):
    yield from ENDS
    for index in range(depth):
        yield from (f"{BLOCKS}.{index}.{parent}.{name}" for parent, name in PROJECTIONS)


def layout(path):
    name, unet = _checked(path)
    widths, stored = {}, set()
    for stage, place, depth in STAGES:
        for key in _stage_keys(depth):
            dtype, widths[f"{place}.{key}"] = headers.matrix(name, unet, f"{stage}.{key}", _refuse)
            if dtype not in FILE_FORMATS:
                raise _refuse(name, f"stores {stage}.{key} as {dtype}")
            stored.add(dtype)
    return next(name for dtype, name in FILE_FORMATS.items() if dtype in stored), widths


def checkpoint_name(path):
    for stage, place, _depth in STAGES:
        if path.startswith(f"{place}."):
            return stage + path[len(place):]
    raise KeyError(path)


def pipeline_config():
    found = importlib.util.find_spec(CORE_PACKAGE)
    folders = [Path(folder) / PIPELINE_CONFIG for folder in (found.submodule_search_locations or ())] if found else []
    folder = next((folder for folder in folders if folder.is_dir()), None)
    if folder is None:
        raise EngineError("core_contract", "the core does not hold the SDXL pipeline configuration", {"attribute": PIPELINE_CONFIG})
    return str(folder)


def _model(kind, path, part, dtype):
    accepts(path)
    model = kind.from_single_file(str(path), config=pipeline_config(), subfolder=part, torch_dtype=dtype, local_files_only=True)
    return model.eval().requires_grad_(False)


def load_denoiser(path):
    from diffusers import UNet2DConditionModel

    return _model(UNet2DConditionModel, path, "unet", torch.bfloat16)


def load_vae(path):
    from diffusers import AutoencoderKL

    return _model(AutoencoderKL, path, "vae", torch.float32)


class TextEncoders:
    def __init__(self, tokenizers, encoders):
        self.tokenizers = tokenizers
        self.encoders = encoders

    def to(self, device):
        for encoder in self.encoders:
            encoder.to(device)
        return self


def load_text_encoder(path):
    from diffusers import StableDiffusionXLPipeline

    accepts(path)
    pipeline = StableDiffusionXLPipeline.from_single_file(
        str(path), config=pipeline_config(), unet=None, vae=None, torch_dtype=torch.float32, local_files_only=True,
    )
    encoders = [encoder.eval().requires_grad_(False) for encoder in (pipeline.text_encoder, pipeline.text_encoder_2)]
    return TextEncoders((pipeline.tokenizer, pipeline.tokenizer_2), encoders)


def _chunks(tokenizer, text):
    start, end = tokenizer.bos_token_id, tokenizer.eos_token_id
    ids = tokenizer(text, truncation=False, verbose=False).input_ids
    words = ids[1:-1] or ids
    parts = [words[index:index + CHUNK] for index in range(0, len(words), CHUNK)]
    return torch.tensor([[start, *part, *[end] * (CHUNK - len(part)), end] for part in parts])


def _encode(encoders, text):
    states = []
    for tokenizer, encoder in zip(encoders.tokenizers, encoders.encoders):
        found = encoder(_chunks(tokenizer, text).to(encoder.device), output_hidden_states=True)
        states.append(found.hidden_states[TEXT_LAYER].flatten(0, 1))
    context = torch.cat(states, dim=-1)
    pooled = found.text_embeds[:1]
    return torch.cat([pad(pooled, (0, context.shape[-1] - pooled.shape[-1])), context])


def encode_captions(encoders, texts):
    with torch.no_grad():
        return [{"context": _encode(encoders, text)} for text in texts]


def _onto(vae, tensor):
    return tensor.to(vae.device, vae.dtype)


def encode_images(vae, pixels):
    shape = list(pixels.shape)
    if pixels.ndim != 4 or shape[1] != RGB or shape[2] % SIDE_MULTIPLE or shape[3] % SIDE_MULTIPLE:
        raise EngineError(
            "internal", f"pixels must be [batch, {RGB}, height, width] with sides in multiples of {SIDE_MULTIPLE}, got {shape}",
            {"shape": shape},
        )
    with torch.no_grad():
        return vae.encode(_onto(vae, pixels)).latent_dist.mode() * vae.config.scaling_factor


def decode(vae, latents):
    with torch.no_grad():
        return vae.decode(_onto(vae, latents) / vae.config.scaling_factor).sample.float().clamp(-1.0, 1.0)
