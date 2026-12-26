import contextlib
import hashlib
import logging
import time

import torch
from torch.nn.functional import mse_loss

from . import checkpoint, compilation, hardware, memory, optim
from .average import WeightAverage
from .captions import UNCONDITIONAL, class_text
from .data import epoch_batches, face_weights
from .errors import EngineError
from .latents import preservation_area, preservation_bucket
from .lora import rank_mask
from .progress import Progress
from .protocol import WARNING

FLIP_PROBABILITY = 0.5
GENERATORS = ("data", "noise", "sigma", "augment")
PRESERVATION_NOISE = "preservation"
LORA_SEED = "lora"
SEED_BYTES = 8
EMA_UPDATES = "ema_updates"
NO_FACE_BOX = "no image of this dataset version has a face box, so the loss weight stays the same everywhere"
BLOCKS_NOT_KEPT = "the graphics card ran out of memory with {count} blocks kept in it; the run goes on without keeping them, with slower steps"

logger = logging.getLogger(__name__)


def derived_seed(seed, name):
    return int.from_bytes(hashlib.sha256(f"{seed}:{name}".encode("ascii")).digest()[:SEED_BYTES], "little") >> 1


class Trainer:
    def __init__(self, config, adapter, items, journal, loss_log):
        self.config = config
        self.adapter = adapter
        self.items = items
        self.journal = journal
        self.loss_log = loss_log
        names = GENERATORS if preservation_area(config) is None else (*GENERATORS, PRESERVATION_NOISE)
        self.generators = {name: torch.Generator().manual_seed(derived_seed(config.seed, name)) for name in names}
        self.progress = Progress(config.training, journal)
        self.batches = ()
        self.position = 0
        self.sample_losses = []
        self.preservation_pass = None
        self.resumed = None
        self.resumed_live = None
        self.undo_compilation = None
        self.uncompile = None
        self.conditions = None
        self.latents = None
        self.denoiser = None
        self.injection = None
        self.optimizer = None
        self.scheduler = None
        self.average = None

    @property
    def step(self):
        return self.journal.step

    def state(self):
        return {
            "step": self.step,
            "batches": [list(batch) for batch in self.batches],
            "position": self.position,
            "generators": self._generator_states(),
            "scheduler": self.scheduler.state_dict(),
            "loss_ema": self.progress.loss_ema,
            "elapsed_s": self.progress.elapsed,
            **({EMA_UPDATES: self.average.updates} if self.average else {}),
        }

    def weights(self):
        return self.average.states() if self.average else (self.injection.state_dict(), None)

    def weights_to_show(self):
        return self.average.shown() if self.average else contextlib.nullcontext()

    def resume(self, checkpoint_dir):
        self.resumed = checkpoint.load_checkpoint(checkpoint_dir)
        if self.config.training.ema_decay:
            self.resumed_live = checkpoint.load_live(checkpoint_dir)
        *_, state = self.resumed
        self.journal.step = state["step"]
        self.batches = tuple(tuple(batch) for batch in state["batches"])
        self.position = state["position"]
        self._restore_generators(state["generators"])
        self.progress.loss_ema = state["loss_ema"]
        self.progress.elapsed = state["elapsed_s"]

    def _generator_states(self):
        return {name: checkpoint.generator_state(generator) for name, generator in self.generators.items()}

    def _restore_generators(self, states):
        for name, generator in self.generators.items():
            checkpoint.restore_generator(generator, states[name])

    def attach(self, denoiser, conditions, latents):
        config = self.config
        self.conditions = conditions
        self.latents = latents
        self.denoiser = denoiser
        with torch.random.fork_rng(devices=[]):
            torch.manual_seed(derived_seed(config.seed, LORA_SEED))
            denoiser.inject()
        self.injection = denoiser.injection
        denoiser.attach_training_lora()
        denoiser.offload()
        denoiser.checkpoint_gradients()
        self.optimizer = optim.build_optimizer(self.injection.parameters(), config.optimizer)
        self.scheduler = optim.build_scheduler(self.optimizer, config.optimizer, config.training.max_steps)
        if self.resumed is not None:
            lora_state, optimizer_state, trainer_state = self.resumed
            self.injection.load_state_dict(self.resumed_live or lora_state)
            self.optimizer.load_state_dict(optimizer_state)
            self.scheduler.load_state_dict(trainer_state["scheduler"])
            self._apply_learning_rate()
        elif config.lora.init is not None:
            self.injection.load_state_dict(checkpoint.load_init(config.lora.init))
        if config.training.ema_decay:
            self.average = WeightAverage(self.injection, config.training.ema_decay)
            if self.resumed is not None:
                self.average.restore(lora_state, trainer_state[EMA_UPDATES])
        self.resumed = self.resumed_live = None

    def _apply_learning_rate(self):
        lr = self.config.optimizer.lr
        self.scheduler.base_lrs = [lr for _ in self.scheduler.base_lrs]
        for group, factor in zip(self.optimizer.param_groups, self.scheduler.lr_lambdas):
            group["initial_lr"] = lr
            group["lr"] = lr * factor(self.scheduler.last_epoch)

    def check_faces(self):
        if self._face_weights() != (1, 1) and all(item.face is None for item in self.items):
            self.journal.warn(NO_FACE_BOX)

    def compile(self):
        missing = compilation.missing_for_compilation(self.denoiser.device)
        if missing is not None:
            self.journal.warn(compilation.COMPILE_SKIPPED.format(reason=missing))
            return
        self.undo_compilation = self.uncompile = memory.compile_blocks(self.denoiser.layers)
        logger.info("blocks compiled")

    def advance(self):
        loss, lr = self._step_with_kept_blocks() if self.denoiser.keeps_blocks else self._step()
        self.progress.report(loss, lr)

    def _step(self):
        return self._train_step() if self.undo_compilation is None else self._first_compiled_step()

    def _step_with_kept_blocks(self):
        place = self._place()
        try:
            return self._step()
        except torch.OutOfMemoryError as error:
            logger.warning("out of memory with blocks kept on the card: %s", error)
        self._check_every_block()
        self._return_to(place)
        hardware.release(self.denoiser.device)
        self.journal.warn(BLOCKS_NOT_KEPT.format(count=self.config.memory_preset.unchecked_blocks))
        return self._step()

    def _check_every_block(self):
        compiled = self.uncompile is not None
        if compiled:
            self.uncompile()
        self.denoiser.check_every_block()
        if compiled:
            self.undo_compilation = self.uncompile = memory.compile_blocks(self.denoiser.layers)

    def _place(self):
        return self._generator_states(), self.batches, self.position

    def _return_to(self, place):
        generators, self.batches, self.position = place
        self._restore_generators(generators)
        self.sample_losses = []
        self.preservation_pass = None
        self.injection.limit_rank(None)
        self.optimizer.zero_grad(set_to_none=True)

    def _first_compiled_step(self):
        place = self._place()
        undo, self.undo_compilation = self.undo_compilation, None
        try:
            return self._train_step()
        except (EngineError, torch.OutOfMemoryError):
            raise
        except Exception as error:
            logger.warning("compiled blocks failed at the first step", exc_info=error)
            undo()
            self.uncompile = None
            self._return_to(place)
            self.journal.emit(WARNING, message=compilation.COMPILE_FAILED.format(error=type(error).__name__))
            return self._train_step()

    def _train_step(self):
        accumulation = self.config.training.grad_accumulation
        started = time.monotonic()
        losses = []
        for _ in range(accumulation):
            loss = self.micro_step(self._next_batch())
            if not torch.isfinite(loss):
                raise EngineError(
                    "numeric",
                    f"the training loss became {loss.item()} at step {self.step + 1}; the run stopped before the optimizer step",
                    {"step": self.step + 1},
                )
            (loss / accumulation).backward()
            self.preserve(accumulation)
            self.injection.limit_rank(None)
            losses.append(loss.item())
        self._anchor()
        lr = self.optimizer.param_groups[0]["lr"]
        self.optimizer.step()
        if self.average:
            self.average.update()
        self.scheduler.step()
        self.optimizer.zero_grad(set_to_none=True)
        if self.config.lora.anchor_weight:
            with torch.no_grad():
                self.progress.lora_norm = self.injection.squared_norm().sqrt().item()
        self._finish_step(time.monotonic() - started)
        return sum(losses) / len(losses), lr

    def _finish_step(self, seconds):
        self.journal.step += 1
        self.loss_log.write([
            {"step": self.step, "file": self.items[position].file, "sigma": sigma, "loss": loss}
            for position, sigma, loss in self.sample_losses
        ])
        self.sample_losses = []
        self.progress.add_step(seconds)

    def _next_batch(self):
        if self.position >= len(self.batches):
            self.batches = epoch_batches(self.items, self.config.training.batch_size, self.generators["data"])
            self.position = 0
        self.position += 1
        return self.batches[self.position - 1]

    def micro_step(self, batch):
        config, adapter = self.config, self.adapter
        count = len(batch)
        augment = self.generators["augment"]
        dropped = (torch.rand(count, generator=augment) < config.dataset.caption_dropout).tolist()
        flipped = (torch.rand(count, generator=augment) < FLIP_PROBABILITY).tolist() if config.dataset.flip else [False] * count
        latents = self._latents_of(batch, flipped, self.items[batch[0]].bucket)
        noise = torch.randn(latents.shape, generator=self.generators["noise"])
        sigma = adapter.sample_sigmas(count, self.generators["sigma"], config.noise)
        texts = [UNCONDITIONAL if drop else self.caption_of(self.items[position]) for position, drop in zip(batch, dropped)]
        x = self._placed(adapter.noisy_input(latents, noise, sigma))
        if config.lora.rank_by_sigma is not None:
            self.injection.limit_rank(rank_mask(sigma.mean(), config.lora.rank, config.lora.rank_by_sigma))
        prediction = self.denoiser.forward(x, self._placed(sigma), self._conditioning(texts))
        if config.training.preservation:
            self.preservation_pass = (batch, flipped, x, sigma, texts)
        target = adapter.target(latents, noise).to(self.denoiser.device)
        errors = mse_loss(prediction.float(), target, reduction="none")
        losses = self._weighted(errors, batch, flipped)
        self.sample_losses.extend(zip(batch, sigma.tolist(), losses.detach().tolist()))
        return losses.mean()

    def caption_of(self, item):
        if not item.variants:
            return item.caption
        choices = (item.caption, *item.variants)
        return choices[torch.randint(len(choices), (1,), generator=self.generators["augment"]).item()]

    def _latents_of(self, batch, flipped, bucket):
        return torch.stack([self.latents[position, flip, bucket] for position, flip in zip(batch, flipped)]).float()

    def _placed(self, tensor):
        return tensor.to(self.denoiser.device, self.denoiser.dtype)

    def _conditioning(self, texts):
        return self.conditions.batch(texts, self.denoiser.dtype)

    def _face_weights(self):
        return self.config.training.loss_mask, self.config.training.face_loss

    def _weighted(self, errors, batch, flipped):
        outside, inside = self._face_weights()
        if outside == inside == 1:
            return errors.flatten(1).mean(1)
        maps = [face_weights(self.items[position], flip, errors.shape[-2:], outside, inside) for position, flip in zip(batch, flipped)]
        uniform = torch.ones(errors.shape[-2:])
        weights = torch.stack([uniform if found is None else found for found in maps]).to(errors.device)
        weights = weights.view(len(batch), *[1] * (errors.dim() - 3), *errors.shape[-2:]).expand_as(errors)
        return (errors * weights).flatten(1).sum(1) / weights.flatten(1).sum(1).clamp_min(torch.finfo(torch.float32).tiny)

    def preserve(self, accumulation):
        config = self.config
        weight = config.training.preservation
        if not weight:
            return
        batch, flipped, x, sigma, texts = self.preservation_pass
        self.preservation_pass = None
        if self.step % config.training.preservation_every:
            return
        if preservation_area(config) is not None:
            latents = self._latents_of(batch, flipped, preservation_bucket(config, self.items[batch[0]].bucket))
            noise = torch.randn(latents.shape, generator=self.generators[PRESERVATION_NOISE])
            x = self._placed(self.adapter.noisy_input(latents, noise, sigma))
        sigma = self._placed(sigma)
        cond = self._conditioning([class_text(text, config.dataset.trigger) for text in texts])
        with torch.no_grad(), self.injection.disabled():
            target = self.denoiser.forward(x, sigma, cond).float()
        loss = mse_loss(self.denoiser.forward(x, sigma, cond).float(), target)
        (weight * loss / accumulation).backward()
        self.progress.preservation_losses.append(loss.item())

    def _anchor(self):
        weight = self.config.lora.anchor_weight
        if weight:
            (weight * self.injection.squared_norm()).backward()
