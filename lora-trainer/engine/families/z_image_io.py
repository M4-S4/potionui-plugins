from . import flow_io, headers
from .denoiser_file import BlockList, DenoiserFile
from .flow_io import encode_captions, move, widen  # noqa: F401

CAPTION_KEY = "cap_embedder.1"
WIDTH = 3840
PROJECTIONS = ("attention.qkv", "attention.out", "feed_forward.w1", "feed_forward.w2", "feed_forward.w3")
FAMILY = "Z-Image"
TEXT_ENCODER_VARIANT = "zimage"
TEXT_ENCODER_ROLE = "z_image_qwen3"
TEXT_ENCODER_FILE = "Qwen3-4B text encoder file"
TEXT_WIDTH = 2560
LATENT_SCALE = 0.3611
LATENT_SHIFT = 0.1159


class ZImageDenoiserFile(DenoiserFile):
    def examine(self, name, tensors):
        _, (_, width) = headers.matrix(name, tensors, CAPTION_KEY, self.refuse)
        if width != WIDTH:
            raise self.refuse(name, f"is {width} wide where {FAMILY} is {WIDTH}")


DENOISER = ZImageDenoiserFile(
    model=f"a {FAMILY}",
    needed=f"{FAMILY} training needs a {FAMILY} Base diffusion model in safetensors format, bf16 or int8 ConvRot with fused qkv",
    signature=(f"{CAPTION_KEY}.weight", "x_embedder.weight", "cap_pad_token"),
    blocks={
        "noise_refiner": BlockList("noise refiner block", PROJECTIONS),
        "context_refiner": BlockList("context refiner block", PROJECTIONS),
        "layers": BlockList("main block", PROJECTIONS),
    },
)
accepts, layout, load_denoiser = DENOISER.accepts, DENOISER.layout, DENOISER.load


def load_text_encoder(path):
    return flow_io.load_text_encoder(path, TEXT_ENCODER_VARIANT, TEXT_ENCODER_ROLE, TEXT_WIDTH, FAMILY, TEXT_ENCODER_FILE)


def load_vae(path):
    return flow_io.load_vae(path, FAMILY, kind="flux_ae", channels=16)


def encode_images(vae, pixels):
    return (flow_io.encode_images(vae, pixels) - LATENT_SHIFT) * LATENT_SCALE


def decode(vae, latents):
    return flow_io.decode(vae, latents / LATENT_SCALE + LATENT_SHIFT)
