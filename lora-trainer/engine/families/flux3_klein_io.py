from . import flow_io
from .denoiser_file import BlockList, DenoiserFile
from .flow_io import decode, encode_captions, encode_images, move, widen  # noqa: F401

MODES_PREFIX = "content_mode_blocks."
DISTILLED_PREFIX = "ref_time_in."
FUSED_QKV = "qkv"
SPLIT_QKV = ("q_proj", "k_proj", "v_proj")
PROJECTIONS = ("mlp_in", "attn_out", "mlp_out")
FAMILY = "FLUX 3 Image Klein"
TEXT_ENCODER_VARIANT = "flux3"
TEXT_ENCODER_ROLE = "flux3_qwen3vl"
TEXT_ENCODER_FILE = "Qwen3-VL-4B text encoder file"
TEXT_WIDTH = 2560


class Flux3DenoiserFile(DenoiserFile):
    def examine(self, name, tensors):
        if not any(key.startswith(MODES_PREFIX) for key in tensors):
            raise self.foreign(name)
        if any(key.startswith(DISTILLED_PREFIX) for key in tensors):
            raise self.refuse(name, "is the distilled model, which cannot be trained")

    def projections(self, blocks, tensors):
        fused = any(key.endswith(f".{FUSED_QKV}.weight") for key in tensors)
        return (*((FUSED_QKV,) if fused else SPLIT_QKV), *super().projections(blocks, tensors))


DENOISER = Flux3DenoiserFile(
    model=f"a {FAMILY}",
    needed=f"{FAMILY} training needs the {FAMILY} Base diffusion model in safetensors format, bf16 or int8 ConvRot",
    signature=("emb_in.image.weight", "txt_in.weight"),
    blocks={
        f"{MODES_PREFIX}image": BlockList("image block", PROJECTIONS),
        "txt_mode_blocks": BlockList("text block", PROJECTIONS),
        "single_blocks": BlockList("joint block", PROJECTIONS),
    },
)
accepts, layout, load_denoiser = DENOISER.accepts, DENOISER.layout, DENOISER.load


def load_text_encoder(path):
    flow_io.require_vision_part(path, FAMILY, TEXT_ENCODER_FILE)
    return flow_io.load_text_encoder(path, TEXT_ENCODER_VARIANT, TEXT_ENCODER_ROLE, TEXT_WIDTH, FAMILY, TEXT_ENCODER_FILE)


def load_vae(path):
    return flow_io.load_vae(path, FAMILY)
