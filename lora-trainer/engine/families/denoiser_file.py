from dataclasses import dataclass
from pathlib import Path

from ..config import BF16 as BF16_FORMAT
from ..config import INT8_CONVROT
from ..errors import EngineError
from . import flow_io, headers

DENOISER_PREFIXES = ("model.diffusion_model.", "diffusion_model.")
BF16 = "BF16"
INT8 = "I8"
QUANTISATION_DESCRIPTOR = "comfy_quant"
FORMATS = {BF16: BF16_FORMAT, INT8: INT8_CONVROT}


@dataclass(frozen=True)
class BlockList:
    label: str
    projections: tuple


@dataclass(frozen=True)
class DenoiserFile:
    model: str
    needed: str
    signature: tuple
    blocks: dict
    dtypes: tuple = (BF16, INT8)
    exclusive_prefix: str | None = None

    def refuse(self, name, reason):
        return EngineError("weights", f"{name} {reason}; {self.needed}", {"file": name})

    def foreign(self, name):
        return self.refuse(name, f"is not {self.model} diffusion model")

    def examine(self, name, tensors):
        return None

    def checked(self, path):
        name = Path(path).name
        tensors = headers.strip_prefix(headers.read_header(path, self.refuse), DENOISER_PREFIXES, self.exclusive_prefix)
        if not all(key in tensors for key in self.signature):
            raise self.foreign(name)
        self.examine(name, tensors)
        counts = {
            blocks: headers.count_blocks(name, tensors, blocks, found.label, self.refuse) for blocks, found in self.blocks.items()
        }
        return name, tensors, counts

    def projections(self, blocks, tensors):
        return self.blocks[blocks].projections

    def check_stored(self, name, tensors, key, dtype):
        if dtype not in self.dtypes:
            raise self.refuse(name, f"stores {key} as {dtype}")
        if dtype == INT8 and f"{key}.{QUANTISATION_DESCRIPTOR}" not in tensors:
            raise self.refuse(name, f"stores {key} as int8 without its quantisation descriptor")

    def accepts(self, path):
        self.checked(path)

    def layout(self, path):
        name, tensors, counts = self.checked(path)
        dtypes, widths = set(), {}
        for blocks, count in counts.items():
            for index in range(count):
                for projection in self.projections(blocks, tensors):
                    key = f"{blocks}.{index}.{projection}"
                    dtype, widths[key] = headers.matrix(name, tensors, key, self.refuse)
                    self.check_stored(name, tensors, key, dtype)
                    dtypes.add(dtype)
        return FORMATS[INT8 if INT8 in dtypes else BF16], widths

    def load(self, path):
        self.accepts(path)
        return flow_io.load_denoiser(path)
