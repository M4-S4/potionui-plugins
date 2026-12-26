from . import flow_io
from .causal_vae import QWEN_IMAGE
from .denoiser_file import BlockList, DenoiserFile
from .flow_io import encode_captions, move, widen  # noqa: F401

FAMILY = "Krea 2"
TEXT_ENCODER_ROLE = "qwen3vl_4b"
TEXT_ENCODER_FILE = "Qwen3-VL-4B text encoder file"
TEXT_WIDTH = 2560
DENOISER = DenoiserFile(
    model=f"a {FAMILY}",
    needed=f"{FAMILY} training needs the {FAMILY} Raw diffusion model in safetensors format, bf16 or int8 ConvRot",
    signature=("txtfusion.projector.weight", "first.weight", "txtmlp.1.weight"),
    blocks={"blocks": BlockList(
        "main block", ("attn.wq", "attn.wk", "attn.wv", "attn.gate", "attn.wo", "mlp.gate", "mlp.up", "mlp.down"),
    )},
)
accepts, layout, load_denoiser = DENOISER.accepts, DENOISER.layout, DENOISER.load
encode_images, decode = QWEN_IMAGE.encode_images, QWEN_IMAGE.decode


def load_text_encoder(path):
    return flow_io.load_text_encoder(path, None, TEXT_ENCODER_ROLE, TEXT_WIDTH, FAMILY, TEXT_ENCODER_FILE)


def load_vae(path):
    return QWEN_IMAGE.load(path, FAMILY)
