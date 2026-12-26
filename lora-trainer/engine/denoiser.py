import contextlib
import logging

from safetensors.torch import load_file

from . import hardware, memory, speed_lora, training_lora
from .config import ALL_BLOCKS
from .errors import EngineError
from .lora import inject

BLOCK_COUNTS = ("unchecked_blocks", "offloaded_blocks")

logger = logging.getLogger(__name__)


class Denoiser:
    def __init__(self, config, adapter, device):
        self.config = config
        self.adapter = adapter
        self.device = device
        module = adapter.load_denoiser(config.weights.denoiser.path)
        self.dtype = getattr(module, "compute_dtype", None) or next(module.parameters()).dtype
        self.layers = adapter.blocks(module)
        self.blocks = tuple(self.layers)
        self._check_counts()
        with memory.set_aside(self.layers, config.memory_preset.offloaded_blocks):
            self.module = adapter.move(module, device)
        self.injection = None
        self.training_lora = None
        self.uncheck = None
        self.keeps_blocks = False

    def _check_counts(self):
        for key in BLOCK_COUNTS:
            asked = getattr(self.config.memory_preset, key)
            if asked > len(self.layers):
                raise EngineError(
                    "config",
                    f"memory_preset.{key}: {asked} is more than the {len(self.layers)} blocks of the model",
                    {"key": f"memory_preset.{key}", "blocks": len(self.layers)},
                )

    def inject(self):
        lora = self.config.lora
        targets = self.adapter.lora_targets(self.module)
        self.injection = inject(targets, lora.rank, lora.alpha, self.device, lora.kind, lora.factor, lora.compute)

    def attach_training_lora(self):
        found = self.config.training.training_lora
        if found is not None:
            self.training_lora = training_lora.attach(self.module, load_file(found.path, device=hardware.CPU), found.strength)

    def without_training_lora(self):
        return contextlib.nullcontext() if self.training_lora is None else self.training_lora.disabled()

    def attach_speed_lora(self):
        speed = self.config.samples.speed_lora
        if speed is None:
            return lambda: None
        return speed_lora.attach(self.blocks, load_file(speed.path, device=hardware.CPU), speed.strength)

    def offload(self):
        count = self.config.memory_preset.offloaded_blocks
        if count:
            memory.offload_blocks(self.layers, count, self.device)
            hardware.release(self.device)
            logger.info("%d blocks offloaded to the processor", count)

    def checkpoint_gradients(self):
        preset = self.config.memory_preset
        if preset.gradient_checkpointing == ALL_BLOCKS:
            self.uncheck = memory.enable_checkpointing(self.layers, preset.unchecked_blocks)
            self.keeps_blocks = preset.unchecked_blocks > 0

    def check_every_block(self):
        self.uncheck()
        self.uncheck = memory.enable_checkpointing(self.layers)
        self.keeps_blocks = False

    def forward(self, x, sigma, cond):
        return self.adapter.forward(self.module, x, sigma, cond)
