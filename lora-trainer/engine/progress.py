import logging

from .protocol import PROGRESS

EMA_DECAY = 0.9
HOUR = 3600.0

logger = logging.getLogger(__name__)


class Progress:
    def __init__(self, limits, journal):
        self.limits = limits
        self.journal = journal
        self.loss_ema = None
        self.elapsed = 0.0
        self.session_steps = 0
        self.session_seconds = 0.0
        self.lora_norm = None
        self.preservation_losses = []

    @property
    def finished(self):
        steps = self.limits.max_steps and self.journal.step >= self.limits.max_steps
        hours = self.limits.max_hours and self.elapsed >= self.limits.max_hours * HOUR
        return bool(steps or hours)

    @property
    def steps_per_second(self):
        return self.session_steps / self.session_seconds if self.session_seconds else None

    @property
    def seconds_left(self):
        remaining = []
        if self.limits.max_steps and self.steps_per_second:
            remaining.append(max(0, self.limits.max_steps - self.journal.step) / self.steps_per_second)
        if self.limits.max_hours:
            remaining.append(max(0.0, self.limits.max_hours * HOUR - self.elapsed))
        return min(remaining, default=None)

    def add_step(self, seconds):
        self.elapsed += seconds
        self.session_steps += 1
        self.session_seconds += seconds

    def report(self, loss, lr):
        self.loss_ema = loss if self.loss_ema is None else EMA_DECAY * self.loss_ema + (1 - EMA_DECAY) * loss
        logger.info("step %d loss %.6f", self.journal.step, loss)
        allocated, reserved = self.journal.highest_memory()
        self.journal.emit(
            PROGRESS, step=self.journal.step, total=self.limits.max_steps or None, loss=loss, loss_ema=self.loss_ema, lr=lr,
            it_s=self.steps_per_second, vram_peak_mb=allocated, vram_reserved_mb=reserved, eta_s=self.seconds_left, **self._extras(),
        )

    def _extras(self):
        found = {} if self.lora_norm is None else {"lora_norm": self.lora_norm}
        if self.preservation_losses:
            found["preservation_loss"] = sum(self.preservation_losses) / len(self.preservation_losses)
            self.preservation_losses = []
        return found
