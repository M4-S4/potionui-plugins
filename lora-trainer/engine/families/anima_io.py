import re
from pathlib import Path

from ..errors import EngineError
from . import causal_vae, flow_io, headers, pack

TOKEN_EMBEDDING = "llm_adapter.embed"
SIGNATURE_KEYS = (f"{TOKEN_EMBEDDING}.weight", "llm_adapter.blocks.0.cross_attn.q_proj.weight", "x_embedder.proj.1.weight")
EXCLUSIVE_PREFIX = "net."
PROJECTIONS = (
    *(f"{attention}.{name}" for attention in ("self_attn", "cross_attn") for name in ("q_proj", "k_proj", "v_proj", "output_proj")),
    "mlp.layer1", "mlp.layer2",
)
FAMILY = "Anima"
NEEDED = "Anima training needs the Anima Base diffusion model in safetensors format, bf16 or int8 ConvRot"
TEXT_ENCODER_ROLE = "qwen3_06b"
TEXT_ENCODER_FILE = "Qwen3-0.6B"
TEXT_WIDTH = 1024
TOKENS = "t5xxl_ids"
WEIGHT_SYNTAX = re.compile(r"\\?([()\[\]])")


def _refuse(name, reason):
    return EngineError("weights", f"{name} {reason}; {NEEDED}", {"file": name})


def _checked(path):
    name = Path(path).name
    tensors = headers.strip_prefix(headers.read_header(path, _refuse), flow_io.DENOISER_PREFIXES, EXCLUSIVE_PREFIX)
    if not all(key in tensors for key in SIGNATURE_KEYS):
        raise _refuse(name, "is not an Anima diffusion model")
    return name, tensors, headers.count_blocks(name, tensors, "blocks.", "main", _refuse)


def accepts(path):
    _checked(path)


def layout(path):
    name, tensors, count = _checked(path)
    keys = [f"blocks.{index}.{projection}" for index in range(count) for projection in PROJECTIONS]
    return flow_io.projection_layout(name, tensors, keys, _refuse)


def load_denoiser(path):
    accepts(path)
    return flow_io.load_denoiser(path)


def load_text_encoder(path):
    return flow_io.load_text_encoder(path, None, TEXT_ENCODER_ROLE, TEXT_WIDTH, FAMILY, TEXT_ENCODER_FILE)


def literal(text):
    return WEIGHT_SYNTAX.sub(r"\\\1", text)


def encode_captions(encoder, texts):
    rows = []
    for text in texts:
        result = encoder.encode([literal(text)])
        for name in ("context", TOKENS):
            if name not in result:
                raise EngineError(
                    "core_contract", f"the {flow_io.TEXT_ENCODER} loaded by the core returned no {name!r}",
                    {"component": flow_io.TEXT_ENCODER, "attribute": name},
                )
        rows.append({"context": result["context"][0], "tokens": result[TOKENS][0]})
    packed = pack(rows)
    return packed.context, packed.mask, packed.tokens


def load_vae(path):
    return causal_vae.load_vae(path, causal_vae.QWEN_IMAGE, FAMILY, causal_vae.QWEN_IMAGE_FILE)


def encode_images(vae, pixels):
    return causal_vae.encode_images(vae, pixels, causal_vae.QWEN_IMAGE)


def decode(vae, latents):
    return causal_vae.decode(vae, latents, causal_vae.QWEN_IMAGE)
