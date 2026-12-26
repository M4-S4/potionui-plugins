from . import flow_io, headers
from .denoiser_file import BF16, FORMATS, BlockList, DenoiserFile
from .flow_io import decode, encode_captions, encode_images, move, widen  # noqa: F401

BLOCKS = "layers"
TABLE = "proj"
FUSED_QKV = "qkv"
SPLIT_QKV = ("q", "k", "v")
PROJECTIONS = ("o", "ffn_up_gate", "ffn_down")
FLOAT_DTYPES = (BF16, "F16", "F32")
FAMILY = "MOSS-Image"
TEXT_ENCODER_ROLE = "qwen35_9b"


class MossDenoiserFile(DenoiserFile):
    def checked(self, path):
        name, tensors, counts = super().checked(path)
        for index in range(counts[BLOCKS]):
            for parts in self._parts(name, tensors, index).values():
                for key in parts:
                    self.check_stored(name, tensors, key, headers.weight(name, tensors, key, self.refuse)["dtype"])
        return name, tensors, counts

    def _parts(self, name, tensors, index):
        table = f"{BLOCKS}.{index}.{TABLE}"
        fused, split = f"{table}.{FUSED_QKV}", tuple(f"{table}.{part}" for part in SPLIT_QKV)
        attention = (fused,)
        if f"{fused}.weight" not in tensors and all(f"{key}.weight" in tensors for key in split):
            if any(tensors[f"{key}.weight"]["dtype"] not in FLOAT_DTYPES for key in split):
                raise self.refuse(name, f"has separate quantised q/k/v projections in block {index}, which the core cannot load")
            attention = split
        return {fused: attention, **{key: (key,) for key in (f"{table}.{projection}" for projection in PROJECTIONS)}}

    def layout(self, path):
        name, tensors, counts = self.checked(path)
        dtypes, widths = set(), {}
        for index in range(counts[BLOCKS]):
            for projection, parts in self._parts(name, tensors, index).items():
                found = [headers.matrix(name, tensors, key, self.refuse) for key in parts]
                dtypes.update(dtype for dtype, _ in found)
                widths[projection] = (found[0][1][0], sum(rows for _, (_, rows) in found))
        if len(dtypes) > 1:
            raise self.refuse(name, f"mixes {' and '.join(FORMATS[dtype] for dtype in sorted(dtypes))} projections")
        return FORMATS[dtypes.pop()], widths


DENOISER = MossDenoiserFile(
    model="a MOSS-Image",
    needed="MOSS-Image training needs a MOSS-Image diffusion model, Base or SFT, in safetensors format, bf16 or int8 ConvRot with fused qkv",
    signature=("shared_block_modulation.weight", "layers.0.proj.ffn_up_gate.weight"),
    blocks={BLOCKS: BlockList("block", tuple(f"{TABLE}.{name}" for name in (FUSED_QKV, *PROJECTIONS)))},
    exclusive_prefix="net.",
)
accepts, layout, load_denoiser = DENOISER.accepts, DENOISER.layout, DENOISER.load


def load_text_encoder(path):
    return flow_io.load_detected_text_encoder(path, TEXT_ENCODER_ROLE, FAMILY, f"text encoder file of {FAMILY}")


def load_vae(path):
    return flow_io.load_vae(path, FAMILY)
