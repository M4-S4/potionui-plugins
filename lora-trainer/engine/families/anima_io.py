import re

from . import flow_io, pack
from .causal_vae import QWEN_IMAGE
from .denoiser_file import BlockList, DenoiserFile
from .flow_io import CONTEXT, move, widen  # noqa: F401

TOKEN_EMBEDDING = "llm_adapter.embed"
FAMILY = "Anima"
TEXT_ENCODER_ROLE = "qwen3_06b"
TEXT_ENCODER_FILE = "Qwen3-0.6B text encoder file"
TEXT_WIDTH = 1024
TOKENS = "t5xxl_ids"
WEIGHT_SYNTAX = re.compile(r"\\?([()\[\]])")
DENOISER = DenoiserFile(
    model=f"an {FAMILY}",
    needed=f"{FAMILY} training needs the {FAMILY} Base diffusion model in safetensors format, bf16 or int8 ConvRot",
    signature=(f"{TOKEN_EMBEDDING}.weight", "llm_adapter.blocks.0.cross_attn.q_proj.weight", "x_embedder.proj.1.weight"),
    blocks={"blocks": BlockList("main block", (
        *(f"{attention}.{name}" for attention in ("self_attn", "cross_attn") for name in ("q_proj", "k_proj", "v_proj", "output_proj")),
        "mlp.layer1", "mlp.layer2",
    ))},
    exclusive_prefix="net.",
)
accepts, layout, load_denoiser = DENOISER.accepts, DENOISER.layout, DENOISER.load
encode_images, decode = QWEN_IMAGE.encode_images, QWEN_IMAGE.decode


def load_text_encoder(path):
    return flow_io.load_text_encoder(path, None, TEXT_ENCODER_ROLE, TEXT_WIDTH, FAMILY, TEXT_ENCODER_FILE)


def load_vae(path):
    return QWEN_IMAGE.load(path, FAMILY)


def literal(text):
    return WEIGHT_SYNTAX.sub(r"\\\1", text)


def encode_captions(encoder, texts):
    results = [flow_io.encoded(encoder, literal(text), CONTEXT, TOKENS) for text in texts]
    packed = pack([{"context": result[CONTEXT][0], "tokens": result[TOKENS][0]} for result in results])
    return packed.context, packed.mask, packed.tokens
