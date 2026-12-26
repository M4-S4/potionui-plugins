from . import flow_io
from .denoiser_file import BF16, BlockList, DenoiserFile
from .flow_io import decode, encode_images, move, widen  # noqa: F401

STREAMS = ("img", "txt")
GUIDANCE_KEY = "guidance_in.in_layer.weight"


class Flux2DenoiserFile(DenoiserFile):
    def examine(self, name, tensors):
        if GUIDANCE_KEY in tensors:
            raise self.refuse(name, "has a distilled guidance input, which Klein has not")


DENOISER = Flux2DenoiserFile(
    model="a FLUX.2 Klein",
    needed="FLUX.2 Klein training needs a FLUX.2 Klein diffusion model in safetensors format, bf16",
    signature=("double_stream_modulation_img.lin.weight", "img_in.weight"),
    blocks={
        "double_blocks": BlockList("double block", tuple(
            f"{stream}_{name}" for stream in STREAMS for name in ("attn.qkv", "attn.proj", "mlp.0", "mlp.2")
        )),
        "single_blocks": BlockList("single block", ("linear1", "linear2")),
    },
    dtypes=(BF16,),
)
accepts, layout, load_denoiser = DENOISER.accepts, DENOISER.layout, DENOISER.load


def load_text_encoder(path):
    return flow_io.load_detected_text_encoder(path, "qwen3_4b", "FLUX.2 Klein 4B", "Qwen3-4B text encoder file")


def load_vae(path):
    return flow_io.load_vae(path, "FLUX.2 Klein")


def encode_captions(encoder, texts):
    context, mask = flow_io.encode_captions(encoder, texts)
    kept = int(mask.any(dim=0).nonzero().max()) + 1 if mask.any() else 1
    return context[:, :kept], mask[:, :kept]
