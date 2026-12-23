import logging
from functools import partial

import torch

from . import hardware, memory
from .cache import fingerprint
from .caching import CachedEntries
from .captions import run_texts
from .families import pack
from .protocol import CACHING_TEXT
from .run_files import TEXT_KIND

logger = logging.getLogger(__name__)


class Conditions:
    def __init__(self, config, adapter, device, journal):
        self.config = config
        self.adapter = adapter
        self.device = device
        self.journal = journal
        self.contexts = {}

    def compute(self, items, root, between):
        self.journal.enter(CACHING_TEXT)
        adapter, encoder_sha256 = self.adapter, self.config.weights.text_encoder.sha256
        keys = {
            text: fingerprint(TEXT_KIND, adapter.family, adapter.adapter_version, encoder_sha256, text)
            for text in run_texts(self.config, items)
        }
        cached = CachedEntries("text", root / TEXT_KIND, keys, self.journal)
        if cached.missing:
            cached.fill(partial(self._encoded, self._placed_encoder()), between)
            hardware.release(self.device)
        self.contexts = cached.entries

    def add(self, text):
        if text in self.contexts:
            return
        self.contexts[text] = self._encoded(self.adapter.move(self._encoder(), torch.device(hardware.CPU)), text)
        hardware.release(self.device)

    def batch(self, texts, dtype):
        return pack([self.contexts[text] for text in texts]).to(self.device, dtype)

    def _encoder(self):
        return self.adapter.load_text_encoder(self.config.weights.text_encoder.path)

    def _placed_encoder(self):
        adapter, encoder = self.adapter, self._encoder()
        blocks = adapter.text_blocks(encoder)
        if blocks is None:
            placed = hardware.text_encoder_device(self.config, self.device)
            logger.info("text encoder on %s", placed.type)
            return adapter.move(encoder, placed)
        with memory.set_aside(blocks, len(blocks)):
            adapter.move(encoder, self.device)
        memory.offload_blocks(blocks, len(blocks), self.device)
        logger.info("text encoder on %s, its %d blocks offloaded to the processor", self.device.type, len(blocks))
        return encoder

    def _encoded(self, encoder, text):
        (row,) = self.adapter.encode_captions(encoder, [text]).rows()
        return {name: tensor.cpu() for name, tensor in row.items()}
