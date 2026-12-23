import contextlib
import gc
import hashlib
import importlib.util
import logging
import os
import shutil
import sysconfig
import threading
import time
from dataclasses import replace
from pathlib import Path

import torch
from safetensors.torch import load_file

from . import ENGINE_VERSION, checkpoint, memory, optim, speed_lora, training_lora
from .cache import TensorCache, fingerprint
from .captions import class_text
from .config import COMPILE_BLOCKS, load_config
from .data import bucket_size, epoch_batches, face_weights, load_pixels, read_dataset
from .errors import EngineError, classify
from .families import adapter_for, pack
from .lora import inject, rank_mask
from .protocol import (
    CHECKPOINT, DONE, FAILED, MEMORY, PERIODS, SAMPLE, STOP, STOPPED, YIELD, YIELDED, Control, EventWriter, Heartbeat, LossLog,
)
from .sampling import denoise, samples_side, write_png

CONFIG_FILE = "config.yaml"
LOG_FILE = "engine.log"
LOG_FORMAT = "%(asctime)s %(levelname)s %(message)s"
CACHE_DIR = "cache"
TEXT_KIND = "text"
LATENT_KIND = "latents"
TEXT_CACHE = f"{CACHE_DIR}/{TEXT_KIND}"
LATENT_CACHE = f"{CACHE_DIR}/{LATENT_KIND}"
SAMPLES_DIR = "samples"
RENDERS_DIR = "renders"
PNG_SUFFIX = ".png"
HEARTBEAT_SECONDS = 0.5
EMA_DECAY = 0.9
FLIP_PROBABILITY = 0.5
UNCONDITIONAL = ""
GENERATORS = ("data", "noise", "sigma", "augment")
PRESERVATION_NOISE = "preservation"
PRESERVATION_AREA = "training.preservation_area"
LORA_SEED = "lora"
SEED_BYTES = 8
MEBIBYTE = 2**20
HOUR = 3600.0
CUDA = "cuda"
CPU = "cpu"
GRADIENT_CHECKPOINTING_ON = "all"
ENDINGS = {STOP: STOPPED, YIELD: YIELDED}
NOTHING_TO_SAVE = "no training step was made since the last checkpoint, so no checkpoint was written"
PROMPT = "prompt"
FREE_LABEL = "free"
SEED_STRIDE = 1000003
SEED_LIMIT = 2**63
CHECKPOINT_EVERY = "checkpoint_every"
SAMPLE_EVERY = "sample_every"
PERIODS_REFUSED = "the new periods were refused: checkpoints need a whole number of steps from 1, samples from 0"
TRITON = "triton"
NOT_ON_CARD = "the run is not on a graphics card"
NO_TRITON = "Triton is not installed"
NO_C_COMPILER = "no C compiler is installed"
C_COMPILERS = ("clang", "gcc")
NO_PYTHON_HEADERS = "the Python headers are not installed"
PYTHON_HEADER = "Python.h"
INCLUDE_VARIABLES = ("CPATH", "C_INCLUDE_PATH")
COMPILE_SKIPPED = "the blocks are not compiled: {reason}; the run goes on without compilation"
NO_FACE_BOX = "no image of this dataset version has a face box, so the loss weight stays the same everywhere"
COMPILE_FAILED = "the compiled blocks failed at the first step ({error}); the run goes on without compilation"

logger = logging.getLogger(__name__)


class Ending(Exception):
    def __init__(self, status):
        super().__init__(status)
        self.status = status


def whole(value):
    return isinstance(value, int) and not isinstance(value, bool)


def derived_seed(seed, name):
    return int.from_bytes(hashlib.sha256(f"{seed}:{name}".encode("ascii")).digest()[:SEED_BYTES], "little") >> 1


def free_mib(device):
    return torch.cuda.mem_get_info(device)[0] / MEBIBYTE


def card_name(device):
    return torch.cuda.get_device_name(device) if device.type == CUDA else None


def text_encoder_device(config, device):
    preset = config.memory_preset
    if not preset.text_encoder_on_cpu:
        return device
    wanted = preset.text_encoder_gpu_min_free_mib
    if wanted is not None and device.type == CUDA and free_mib(device) >= wanted:
        return device
    return torch.device(CPU)


def memory_peaks(device):
    if device.type != CUDA:
        return None, None
    return torch.cuda.max_memory_allocated() / MEBIBYTE, torch.cuda.max_memory_reserved() / MEBIBYTE


def memory_reading(device):
    if device.type != CUDA:
        return None
    free, total = torch.cuda.mem_get_info(device)
    return {
        "allocated_mb": torch.cuda.memory_allocated(device) / MEBIBYTE,
        "reserved_mb": torch.cuda.memory_reserved(device) / MEBIBYTE,
        "peak_allocated_mb": torch.cuda.max_memory_allocated(device) / MEBIBYTE,
        "peak_reserved_mb": torch.cuda.max_memory_reserved(device) / MEBIBYTE,
        "free_mb": free / MEBIBYTE,
        "total_mb": total / MEBIBYTE,
    }


def reset_peaks(device):
    if device.type == CUDA:
        torch.cuda.reset_peak_memory_stats(device)


def higher(left, right):
    return right if left is None else left if right is None else max(left, right)


def decode_device(config, device):
    return torch.device(CPU) if config.memory_preset.decode_on_cpu else device


def compile_ready(device):
    if device.type != CUDA:
        return NOT_ON_CARD
    if importlib.util.find_spec(TRITON) is None:
        return NO_TRITON
    if not os.environ.get("CC") and not any(shutil.which(name) for name in C_COMPILERS):
        return NO_C_COMPILER
    if not any((Path(folder) / PYTHON_HEADER).is_file() for folder in include_folders()):
        return NO_PYTHON_HEADERS
    return None


def include_folders():
    folders = [sysconfig.get_paths()["include"]]
    for name in INCLUDE_VARIABLES:
        folders += [folder for folder in os.environ.get(name, "").split(os.pathsep) if folder]
    return folders


def empty_cache(device):
    if device.type == CUDA:
        torch.cuda.empty_cache()


def release(device):
    gc.collect()
    empty_cache(device)


def next_lever(config):
    if config.memory_preset.gradient_checkpointing != GRADIENT_CHECKPOINTING_ON:
        return f"turn gradient checkpointing on (memory_preset.gradient_checkpointing: {GRADIENT_CHECKPOINTING_ON})"
    if config.training.batch_size > 1:
        accumulation = config.training.batch_size * config.training.grad_accumulation
        return f"train with batch size 1 and gradient accumulation {accumulation}"
    return f"choose a bucket area smaller than {config.buckets.area} pixels"


def out_of_memory(config, exception):
    preset = config.memory_preset.id
    lever = next_lever(config)
    return EngineError(
        "out_of_memory",
        f"the device ran out of memory with the memory preset {preset}; next, {lever}",
        {"preset": preset, "lever": lever, "type": type(exception).__name__},
    )


class Run:
    def __init__(self, run_dir, state_dir=None):
        self.run_dir = run_dir
        self.state_dir = state_dir or run_dir
        self.events = EventWriter(self.state_dir)
        self.control = Control(self.state_dir)
        self.loss_log = LossLog(run_dir)
        self.sample_losses = []
        self.device = torch.device(CUDA if torch.cuda.is_available() else CPU)
        self.config = None
        self.phase = None
        self.step = 0
        self.saved_step = 0
        self.sampled_step = None
        self.peaks = (None, None)
        self.compile_undo = None
        self.wanted = None
        self.resumed = None
        self.resumed_step = None
        self.encoder = None
        self.vae = None
        self.module = None
        self.blocks = ()
        self.layers = ()
        self.injection = None
        self.training_lora = None
        self.optimizer = None
        self.scheduler = None
        self.batches = ()
        self.position = 0
        self.loss_ema = None
        self.lora_norm = None
        self.pending = None
        self.preservation_losses = []
        self.elapsed = 0.0
        self.session_steps = 0
        self.session_seconds = 0.0
        self.stop_beating = threading.Event()
        self.beating = threading.Thread(target=self.beat, daemon=True)

    def main(self):
        try:
            return self.conclude()
        finally:
            self.stop_beating.set()
            if self.beating.is_alive():
                self.beating.join()

    def conclude(self):
        try:
            status = self.execute()
        except Ending as ending:
            status = ending.status
        except BaseException as exception:
            error = self.describe(exception)
            logger.error("run failed: %s", error.message, exc_info=exception)
            self.events.emit("error", **error.as_event())
            self.events.emit("finished", status=FAILED, step=self.step)
            return 1
        self.note_memory()
        if status == YIELDED:
            self.release_models()
            self.events.emit("released")
        logger.info("run %s at step %d", status, self.step)
        self.events.emit("finished", status=status, step=self.step)
        return 0

    def describe(self, exception):
        if isinstance(exception, torch.OutOfMemoryError) and self.config is not None:
            return out_of_memory(self.config, exception)
        return classify(exception)

    def beat(self):
        heartbeat = Heartbeat(self.state_dir)
        while True:
            try:
                heartbeat.beat(self.phase, self.step)
            except OSError as error:
                logger.warning("heartbeat not written: %s", error)
            if self.stop_beating.is_set():
                return
            self.stop_beating.wait(HEARTBEAT_SECONDS)

    def execute(self):
        config = self.config = load_config(self.run_dir / CONFIG_FILE)
        self.adapter = adapter_for(config)
        if config.memory_preset.offloaded_blocks and config.memory_preset.compile == COMPILE_BLOCKS:
            raise EngineError(
                "config",
                "memory_preset.offloaded_blocks: offloaded blocks cannot be compiled, set compile to off",
                {"key": "memory_preset.offloaded_blocks"},
            )
        self.items = read_dataset(config.dataset, config.buckets)
        self.adapter.accepts(config.weights.denoiser.path)
        self.generators = {name: torch.Generator().manual_seed(derived_seed(config.seed, name)) for name in self.generator_names()}
        found = checkpoint.latest_complete(self.run_dir)
        if found is not None:
            self.resumed_step = found[0]
            self.resumed = checkpoint.load_checkpoint(found[1])
            self.restore_trainer(self.resumed[2])
        self.loss_log.start(self.resumed_step)
        self.events.emit(
            "started", run_id=config.run_id, family=config.family, engine_version=ENGINE_VERSION, pid=os.getpid(),
            device=self.device.type, card=card_name(self.device), resumed_step=self.resumed_step,
        )
        logger.info("run %s started on %s at step %d", config.run_id, self.device.type, self.step)
        self.beating.start()
        if self.budget_reached():
            return DONE
        self.cache_texts()
        self.cache_latents()
        self.train()
        return DONE

    @property
    def cache_root(self):
        return Path(self.config.cache_dir) if self.config.cache_dir else self.run_dir / CACHE_DIR

    def enter(self, phase):
        if self.phase is not None:
            self.note_memory()
        self.phase = phase
        logger.info("phase %s", phase)
        self.events.emit("phase", phase=phase)

    def note_memory(self):
        reading = memory_reading(self.device)
        if reading is None:
            return
        self.peaks = (higher(self.peaks[0], reading["peak_allocated_mb"]), higher(self.peaks[1], reading["peak_reserved_mb"]))
        self.events.emit(MEMORY, phase=self.phase, step=self.step, **reading)
        reset_peaks(self.device)

    def count(self, done, total):
        self.events.emit("count", phase=self.phase, done=done, total=total)

    def check_commands(self):
        commands = self.control.poll()
        if PERIODS in commands:
            self.change_periods(commands[PERIODS] or {})
        if SAMPLE in commands:
            self.wanted = commands[SAMPLE] or {}
        if CHECKPOINT in commands and (self.module is None or not self.save()):
            self.events.emit("warning", message=NOTHING_TO_SAVE)
        self.end_on(commands)
        if self.wanted is not None and self.module is not None:
            prompt = self.wanted.get(PROMPT)
            self.wanted = None
            self.render_samples(prompt if isinstance(prompt, str) and prompt.strip() else None)
            self.enter("training")

    def end_on(self, commands):
        for command, status in ENDINGS.items():
            if command in commands:
                if self.module is not None:
                    self.save()
                raise Ending(status)

    def change_periods(self, periods):
        checkpoints, samples = self.config.checkpoints, self.config.samples
        checkpoint_every = periods.get(CHECKPOINT_EVERY, checkpoints.every_steps)
        sample_every = periods.get(SAMPLE_EVERY, samples.every_steps)
        if not (whole(checkpoint_every) and checkpoint_every >= 1 and whole(sample_every) and sample_every >= 0):
            self.events.emit("warning", message=PERIODS_REFUSED)
            return
        self.config = replace(
            self.config,
            checkpoints=replace(checkpoints, every_steps=checkpoint_every),
            samples=replace(samples, every_steps=sample_every),
        )
        logger.info("periods: checkpoints every %d steps, samples every %d steps", checkpoint_every, sample_every)

    def release_models(self):
        self.encoder = self.vae = self.module = self.injection = self.training_lora = self.optimizer = self.scheduler = None
        self.blocks = ()
        self.layers = ()
        release(self.device)

    @property
    def sampling(self):
        return self.config.samples.every_steps > 0

    def cache_texts(self):
        self.enter("caching_text")
        config, adapter = self.config, self.adapter
        captions = [text for item in self.items for text in (item.caption, *item.variants)]
        if config.training.preservation:
            captions += [self.class_text(text) for text in captions]
        texts = dict.fromkeys(captions + [UNCONDITIONAL] + list(config.samples.prompts))
        store = TensorCache(self.cache_root / TEXT_KIND)
        keys = {
            text: fingerprint("text", adapter.family, adapter.adapter_version, config.weights.text_encoder.sha256, text)
            for text in texts
        }
        entries = {text: store.get(key) for text, key in keys.items()}
        missing = [text for text, entry in entries.items() if entry is None]
        logger.info("text cache: %d of %d entries to compute", len(missing), len(entries))
        self.count(0, len(missing))
        if missing:
            self.encoder = self.placed_encoder()
            for done, text in enumerate(missing, 1):
                self.check_commands()
                entries[text] = self.encoded(self.encoder, text)
                store.put(keys[text], entries[text])
                self.count(done, len(missing))
            self.encoder = None
            release(self.device)
        self.contexts = entries
        self.check_commands()

    def placed_encoder(self):
        adapter = self.adapter
        encoder = adapter.load_text_encoder(self.config.weights.text_encoder.path)
        blocks = adapter.text_blocks(encoder)
        if blocks is None:
            placed = text_encoder_device(self.config, self.device)
            logger.info("text encoder on %s", placed.type)
            return adapter.move(encoder, placed)
        with memory.set_aside(blocks, len(blocks)):
            adapter.move(encoder, self.device)
        memory.offload_blocks(blocks, len(blocks), self.device)
        logger.info("text encoder on %s, its %d blocks offloaded to the processor", self.device.type, len(blocks))
        return encoder

    def cache_latents(self):
        self.enter("caching_latents")
        config, adapter = self.config, self.adapter
        store = TensorCache(self.cache_root / LATENT_KIND)
        flips = (False, True) if config.dataset.flip else (False,)
        keys = {
            (position, flipped, bucket): fingerprint(
                "latents", adapter.family, adapter.adapter_version, config.weights.vae.sha256, item.sha256, *bucket, flipped,
            )
            for position, item in enumerate(self.items)
            for flipped in flips
            for bucket in dict.fromkeys((item.bucket, self.preservation_bucket(item.bucket)))
        }
        entries = {view: store.get(key) for view, key in keys.items()}
        missing = [view for view, entry in entries.items() if entry is None]
        logger.info("latent cache: %d of %d entries to compute", len(missing), len(entries))
        self.count(0, len(missing))
        if missing or self.sampling:
            self.vae = adapter.move(adapter.load_vae(config.weights.vae.path), self.device)
        for done, view in enumerate(missing, 1):
            self.check_commands()
            position, flipped, bucket = view
            pixels = load_pixels(replace(self.items[position], bucket=bucket), flipped)[None]
            entries[view] = {"latents": adapter.encode_images(self.vae, pixels)[0].cpu()}
            store.put(keys[view], entries[view])
            self.count(done, len(missing))
        if self.sampling:
            self.vae = adapter.move(self.vae, CPU)
            empty_cache(self.device)
        else:
            self.vae = None
            release(self.device)
        self.latents = {view: entry["latents"] for view, entry in entries.items()}
        self.check_commands()

    @property
    def preservation_area(self):
        training = self.config.training
        return training.preservation_area if training.preservation else None

    def generator_names(self):
        return GENERATORS if self.preservation_area is None else (*GENERATORS, PRESERVATION_NOISE)

    def preservation_bucket(self, bucket):
        area = self.preservation_area
        if area is None or bucket[0] * bucket[1] <= area:
            return bucket
        try:
            return bucket_size(*bucket, self.config.buckets, area)
        except ValueError as error:
            raise EngineError("config", f"{PRESERVATION_AREA}: {error}", {"key": PRESERVATION_AREA}) from error

    def injected(self, module):
        lora = self.config.lora
        return inject(self.adapter.lora_targets(module), lora.rank, lora.alpha, self.device, lora.kind, lora.factor, lora.compute)

    def placed_denoiser(self):
        adapter, preset = self.adapter, self.config.memory_preset
        module = adapter.load_denoiser(self.config.weights.denoiser.path)
        self.dtype = getattr(module, "compute_dtype", None) or next(module.parameters()).dtype
        blocks = adapter.blocks(module)
        for key in ("unchecked_blocks", "offloaded_blocks"):
            if getattr(preset, key) > len(blocks):
                raise EngineError(
                    "config",
                    f"memory_preset.{key}: {getattr(preset, key)} is more than the {len(blocks)} blocks of the model",
                    {"key": f"memory_preset.{key}", "blocks": len(blocks)},
                )
        with memory.set_aside(blocks, preset.offloaded_blocks):
            return adapter.move(module, self.device)

    def prepare(self):
        self.enter("training")
        config, adapter = self.config, self.adapter
        module = self.placed_denoiser()
        with torch.random.fork_rng(devices=[]):
            torch.manual_seed(derived_seed(config.seed, LORA_SEED))
            self.injection = self.injected(module)
        self.training_lora = self.attached_training_lora(module)
        preset = config.memory_preset
        blocks = adapter.blocks(module)
        self.blocks = tuple(blocks)
        self.offload(blocks)
        if preset.gradient_checkpointing == GRADIENT_CHECKPOINTING_ON:
            memory.enable_checkpointing(blocks, preset.unchecked_blocks)
        self.layers = blocks
        self.optimizer = optim.build_optimizer(self.injection.parameters(), config.optimizer)
        self.scheduler = optim.build_scheduler(self.optimizer, config.optimizer, config.training.max_steps)
        if self.resumed is not None:
            lora_state, optimizer_state, trainer_state = self.resumed
            self.injection.load_state_dict(lora_state)
            self.optimizer.load_state_dict(optimizer_state)
            self.scheduler.load_state_dict(trainer_state["scheduler"])
            self.apply_learning_rate()
            self.resumed = None
        elif config.lora.init is not None:
            self.injection.load_state_dict(checkpoint.load_init(config.lora.init))
        self.module = module

    def attached_training_lora(self, module):
        found = self.config.training.training_lora
        return None if found is None else training_lora.attach(module, load_file(found.path, device=CPU), found.strength)

    def offload(self, blocks):
        count = self.config.memory_preset.offloaded_blocks
        if count:
            memory.offload_blocks(blocks, count, self.device)
            release(self.device)
            logger.info("%d blocks offloaded to the processor", count)

    def compile(self, blocks):
        reason = compile_ready(self.device)
        if reason is not None:
            logger.warning(COMPILE_SKIPPED.format(reason=reason))
            self.events.emit("warning", message=COMPILE_SKIPPED.format(reason=reason))
            return
        self.compile_undo = memory.compile_blocks(blocks)
        logger.info("blocks compiled")

    def apply_learning_rate(self):
        lr = self.config.optimizer.lr
        self.scheduler.base_lrs = [lr for _ in self.scheduler.base_lrs]
        for group, factor in zip(self.optimizer.param_groups, self.scheduler.lr_lambdas):
            group["initial_lr"] = lr
            group["lr"] = lr * factor(self.scheduler.last_epoch)

    def train(self):
        self.prepare()
        if self.config.training.loss_mask != 1 and all(item.face is None for item in self.items):
            logger.warning(NO_FACE_BOX)
            self.events.emit("warning", message=NO_FACE_BOX)
        if self.sampling and self.config.samples.at_start and self.resumed_step is None:
            self.render_samples()
            self.enter("training")
        self.check_commands()
        if self.config.memory_preset.compile == COMPILE_BLOCKS:
            self.compile(self.layers)
        while not self.budget_reached():
            loss, lr = self.train_step() if self.compile_undo is None else self.first_compiled_step()
            self.report(loss, lr)
            last = self.budget_reached()
            if self.step % self.config.checkpoints.every_steps == 0:
                self.save()
            if self.sampling and self.step % self.config.samples.every_steps == 0 and not last:
                self.render_samples()
                self.enter("training")
            if not last:
                self.check_commands()
        self.save()
        if self.sampling and self.sampled_step != self.step:
            self.render_samples()

    def first_compiled_step(self):
        generators = {name: checkpoint.generator_state(generator) for name, generator in self.generators.items()}
        batches, position = self.batches, self.position
        undo, self.compile_undo = self.compile_undo, None
        try:
            return self.train_step()
        except (EngineError, Ending, torch.OutOfMemoryError):
            raise
        except Exception as error:
            logger.warning("compiled blocks failed at the first step", exc_info=error)
            undo()
            for name, generator in self.generators.items():
                checkpoint.restore_generator(generator, generators[name])
            self.batches, self.position = batches, position
            self.sample_losses = []
            self.optimizer.zero_grad(set_to_none=True)
            self.events.emit("warning", message=COMPILE_FAILED.format(error=type(error).__name__))
            return self.train_step()

    def budget_reached(self):
        training = self.config.training
        steps = training.max_steps and self.step >= training.max_steps
        hours = training.max_hours and self.elapsed >= training.max_hours * HOUR
        return bool(steps or hours)

    def train_step(self):
        accumulation = self.config.training.grad_accumulation
        started = time.monotonic()
        losses = []
        for _ in range(accumulation):
            loss = self.micro_step(self.next_batch())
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
        self.anchor()
        lr = self.optimizer.param_groups[0]["lr"]
        self.optimizer.step()
        self.scheduler.step()
        self.optimizer.zero_grad(set_to_none=True)
        if self.config.lora.anchor_weight:
            with torch.no_grad():
                self.lora_norm = self.injection.squared_norm().sqrt().item()
        seconds = time.monotonic() - started
        self.step += 1
        self.loss_log.write([
            {"step": self.step, "file": self.items[position].file, "sigma": sigma, "loss": loss}
            for position, sigma, loss in self.sample_losses
        ])
        self.sample_losses = []
        self.elapsed += seconds
        self.session_steps += 1
        self.session_seconds += seconds
        return sum(losses) / len(losses), lr

    def preserve(self, accumulation):
        weight = self.config.training.preservation
        if not weight:
            return
        batch, flipped, x, sigma, texts = self.pending
        self.pending = None
        if self.step % self.config.training.preservation_every:
            return
        if self.preservation_area is not None:
            latents = self.latents_of(batch, flipped, self.preservation_bucket(self.items[batch[0]].bucket))
            noise = torch.randn(latents.shape, generator=self.generators[PRESERVATION_NOISE])
            x = self.adapter.noisy_input(latents, noise, sigma).to(self.device, self.dtype)
        sigma = sigma.to(self.device, self.dtype)
        cond = self.conditioning([self.class_text(text) for text in texts])
        with torch.no_grad(), self.injection.disabled():
            target = self.adapter.forward(self.module, x, sigma, cond).float()
        prediction = self.adapter.forward(self.module, x, sigma, cond).float()
        loss = torch.nn.functional.mse_loss(prediction, target)
        (weight * loss / accumulation).backward()
        self.preservation_losses.append(loss.item())

    def class_text(self, text):
        return class_text(text, self.config.dataset.trigger)

    def anchor(self):
        weight = self.config.lora.anchor_weight
        if not weight:
            return
        (weight * self.injection.squared_norm()).backward()

    def next_batch(self):
        if self.position >= len(self.batches):
            self.batches = epoch_batches(self.items, self.config.training.batch_size, self.generators["data"])
            self.position = 0
        self.position += 1
        return self.batches[self.position - 1]

    def latents_of(self, batch, flipped, bucket):
        return torch.stack([self.latents[position, flip, bucket] for position, flip in zip(batch, flipped)]).float()

    def micro_step(self, batch):
        config, adapter = self.config, self.adapter
        count = len(batch)
        augment = self.generators["augment"]
        dropped = (torch.rand(count, generator=augment) < config.dataset.caption_dropout).tolist()
        flipped = (torch.rand(count, generator=augment) < FLIP_PROBABILITY).tolist() if config.dataset.flip else [False] * count
        latents = self.latents_of(batch, flipped, self.items[batch[0]].bucket)
        noise = torch.randn(latents.shape, generator=self.generators["noise"])
        sigma = adapter.sample_sigmas(count, self.generators["sigma"], config.noise)
        texts = [UNCONDITIONAL if drop else self.caption_of(self.items[position]) for position, drop in zip(batch, dropped)]
        x = adapter.noisy_input(latents, noise, sigma).to(self.device, self.dtype)
        sigma_on_device = sigma.to(self.device, self.dtype)
        if config.lora.rank_by_sigma is not None:
            self.injection.limit_rank(rank_mask(sigma.mean(), config.lora.rank, config.lora.rank_by_sigma))
        prediction = adapter.forward(self.module, x, sigma_on_device, self.conditioning(texts))
        if config.training.preservation:
            self.pending = (batch, flipped, x, sigma, texts)
        target = adapter.target(latents, noise).to(self.device)
        errors = torch.nn.functional.mse_loss(prediction.float(), target, reduction="none")
        losses = self.weighted(errors, batch, flipped)
        self.sample_losses.extend(zip(batch, sigma.tolist(), losses.detach().tolist()))
        return losses.mean()

    def weighted(self, errors, batch, flipped):
        outside = self.config.training.loss_mask
        if outside == 1:
            return errors.flatten(1).mean(1)
        maps = [face_weights(self.items[position], flip, errors.shape[-2:], outside) for position, flip in zip(batch, flipped)]
        uniform = torch.ones(errors.shape[-2:])
        weights = torch.stack([uniform if found is None else found for found in maps]).to(errors.device)
        weights = weights.view(len(batch), *[1] * (errors.dim() - 3), *errors.shape[-2:]).expand_as(errors)
        return (errors * weights).flatten(1).sum(1) / weights.flatten(1).sum(1)

    def caption_of(self, item):
        if not item.variants:
            return item.caption
        choices = (item.caption, *item.variants)
        return choices[torch.randint(len(choices), (1,), generator=self.generators["augment"]).item()]

    def conditioning(self, texts):
        return pack([self.contexts[text] for text in texts]).to(self.device, self.dtype)

    def report(self, loss, lr):
        self.loss_ema = loss if self.loss_ema is None else EMA_DECAY * self.loss_ema + (1 - EMA_DECAY) * loss
        it_s = self.session_steps / self.session_seconds if self.session_seconds else None
        training = self.config.training
        remaining = []
        if training.max_steps and it_s:
            remaining.append(max(0, training.max_steps - self.step) / it_s)
        if training.max_hours:
            remaining.append(max(0.0, training.max_hours * HOUR - self.elapsed))
        vram, reserved = memory_peaks(self.device)
        vram, reserved = higher(vram, self.peaks[0]), higher(reserved, self.peaks[1])
        logger.info("step %d loss %.6f", self.step, loss)
        norm = {} if self.lora_norm is None else {"lora_norm": self.lora_norm}
        if self.preservation_losses:
            norm["preservation_loss"] = sum(self.preservation_losses) / len(self.preservation_losses)
            self.preservation_losses = []
        self.events.emit(
            "progress", step=self.step, total=training.max_steps or None, loss=loss, loss_ema=self.loss_ema, lr=lr,
            it_s=it_s, vram_peak_mb=vram, vram_reserved_mb=reserved, eta_s=min(remaining, default=None), **norm,
        )

    def trainer_state(self):
        return {
            "step": self.step,
            "batches": [list(batch) for batch in self.batches],
            "position": self.position,
            "generators": {name: checkpoint.generator_state(generator) for name, generator in self.generators.items()},
            "scheduler": self.scheduler.state_dict(),
            "loss_ema": self.loss_ema,
            "elapsed_s": self.elapsed,
        }

    def restore_trainer(self, state):
        self.step = self.saved_step = state["step"]
        self.batches = tuple(tuple(batch) for batch in state["batches"])
        self.position = state["position"]
        for name, generator in self.generators.items():
            checkpoint.restore_generator(generator, state["generators"][name])
        self.loss_ema = state["loss_ema"]
        self.elapsed = state["elapsed_s"]

    def save(self):
        if self.saved_step == self.step:
            return False
        path = checkpoint.write_checkpoint(
            self.run_dir, self.step, self.injection.state_dict(), self.optimizer.state_dict(), self.trainer_state(),
        )
        if not self.config.checkpoints.keep_optimizer:
            for older in path.parent.iterdir():
                match = checkpoint.STEP_PATTERN.fullmatch(older.name)
                if match and int(match.group(1)) < self.step:
                    (older / checkpoint.OPTIMIZER_FILE).unlink(missing_ok=True)
        self.saved_step = self.step
        relative = path.relative_to(self.run_dir).as_posix()
        logger.info("checkpoint %s", relative)
        self.events.emit("checkpoint", step=self.step, path=relative)
        return True

    def render_samples(self, prompt=None, extra=0):
        self.enter("sampling")
        samples = self.config.samples
        side = samples_side(self.config.buckets, self.config.samples)
        directory = self.run_dir / SAMPLES_DIR
        directory.mkdir(exist_ok=True)
        if prompt is None:
            count = len(samples.prompts)
            first = next_label(directory, self.sample_stem(), count) if extra else 0
            labels = range(first, first + extra) if extra else range(count)
            jobs = [(label, samples.prompts[label % count], sample_seed(samples.seeds, label), {"prompt_index": label % count}) for label in labels]
        else:
            self.encode_prompt(prompt)
            jobs = [(self.free_label(directory), prompt, samples.seeds[0], {PROMPT: prompt})]
        self.load_vae()
        if self.config.memory_preset.decode_on_cpu:
            self.vae = self.adapter.widen(self.vae)
        release(self.device)
        uncond = self.conditioning([UNCONDITIONAL])
        self.count(0, len(jobs))
        listening = self.module.register_forward_pre_hook(self.end_if_asked)
        detach = self.attach_speed_lora()
        try:
            with contextlib.nullcontext() if self.training_lora is None else self.training_lora.disabled():
                self.draw(jobs, directory, uncond, side)
        finally:
            detach()
            listening.remove()
        empty_cache(self.device)
        self.sampled_step = self.step
        logger.info("samples rendered at step %d", self.step)

    def attach_speed_lora(self):
        speed = self.config.samples.speed_lora
        if speed is None:
            return lambda: None
        return speed_lora.attach(self.blocks, load_file(speed.path, device="cpu"), speed.strength)

    def end_if_asked(self, *_):
        self.end_on(self.control.poll(tuple(ENDINGS)))

    def draw(self, jobs, directory, uncond, side):
        samples = self.config.samples
        for done, (label, text, seed, fields) in enumerate(jobs, 1):
            latents = denoise(self.adapter, self.module, self.conditioning([text]), uncond, side, samples, seed)
            release(self.device)
            self.vae = self.adapter.move(self.vae, decode_device(self.config, self.device))
            pixels = self.adapter.decode(self.vae, latents)[0]
            self.vae = self.adapter.move(self.vae, CPU)
            name = f"{self.sample_stem()}-{label}{PNG_SUFFIX}"
            write_png(pixels, directory / name)
            self.events.emit("sample", step=self.step, path=f"{SAMPLES_DIR}/{name}", seed=seed, **fields)
            self.count(done, len(jobs))

    def sample_stem(self):
        return checkpoint.step_name(self.step)

    def free_label(self, directory):
        stem = f"{checkpoint.step_name(self.step)}-{FREE_LABEL}-"
        index = 0
        while (directory / f"{stem}{index}{PNG_SUFFIX}").exists():
            index += 1
        return f"{FREE_LABEL}-{index}"

    def encoded(self, encoder, text):
        (row,) = self.adapter.encode_captions(encoder, [text]).rows()
        return {name: tensor.cpu() for name, tensor in row.items()}

    def encode_prompt(self, prompt):
        if prompt in self.contexts:
            return
        encoder = self.adapter.move(self.adapter.load_text_encoder(self.config.weights.text_encoder.path), torch.device(CPU))
        self.contexts[prompt] = self.encoded(encoder, prompt)
        del encoder
        release(self.device)

    def load_vae(self):
        if self.vae is None:
            self.vae = self.adapter.move(self.adapter.load_vae(self.config.weights.vae.path), CPU)

class Render(Run):
    def __init__(self, run_dir, checkpoint_path, extra=0):
        self.checkpoint_dir = run_dir / checkpoint_path
        self.extra = extra
        super().__init__(run_dir, render_dir(run_dir, checkpoint_path))

    def sample_stem(self):
        return self.checkpoint_dir.name

    def save(self):
        return False

    def execute(self):
        config = self.config = load_config(self.run_dir / CONFIG_FILE)
        self.adapter = adapter_for(config)
        self.adapter.accepts(config.weights.denoiser.path)
        lora_state = checkpoint.load_lora(self.checkpoint_dir)
        self.step = checkpoint.steps_of(self.checkpoint_dir)[-1]
        self.items = []
        self.events.emit(
            "started", run_id=config.run_id, family=config.family, engine_version=ENGINE_VERSION, pid=os.getpid(),
            device=self.device.type, render=self.checkpoint_dir.name,
        )
        logger.info("render of %s started on %s", self.checkpoint_dir.name, self.device.type)
        self.beating.start()
        self.cache_texts()
        self.load_lora_module(lora_state)
        self.render_samples(extra=self.extra)
        return DONE

    def load_lora_module(self, lora_state):
        adapter = self.adapter
        module = self.placed_denoiser()
        self.injection = self.injected(module)
        self.injection.load_state_dict(lora_state)
        self.module = module
        self.blocks = tuple(adapter.blocks(module))
        self.offload(adapter.blocks(module))


def sample_seed(seeds, label):
    return (seeds[label % len(seeds)] + SEED_STRIDE * (label // len(seeds))) % SEED_LIMIT


def sample_label(name, stem):
    prefix = f"{stem}-"
    if not (name.startswith(prefix) and name.endswith(PNG_SUFFIX)):
        return None
    label = name[len(prefix):-len(PNG_SUFFIX)]
    return int(label) if label.isascii() and label.isdigit() else None


def next_label(directory, stem, count):
    labels = [sample_label(path.name, stem) for path in Path(directory).glob(f"{stem}-*{PNG_SUFFIX}")]
    return max([count - 1, *(label for label in labels if label is not None)]) + 1


def render_dir(run_dir, checkpoint_path):
    directory = Path(run_dir) / RENDERS_DIR / Path(checkpoint_path).name
    directory.mkdir(parents=True, exist_ok=True)
    return directory


@contextlib.contextmanager
def log_file(run_dir):
    handler = logging.FileHandler(run_dir / LOG_FILE, encoding="utf-8")
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    package = logging.getLogger("engine")
    package.addHandler(handler)
    package.setLevel(logging.INFO)
    try:
        yield
    finally:
        package.removeHandler(handler)
        handler.close()


def main(run_dir, render=None, extra=0):
    run_dir = Path(run_dir)
    try:
        if render is None:
            with log_file(run_dir):
                return Run(run_dir).main()
        job = Render(run_dir, render, extra)
        with log_file(job.state_dir):
            return job.main()
    except Exception:
        return 1
