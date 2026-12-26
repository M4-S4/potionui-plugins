import contextlib
import logging
import os
from dataclasses import replace
from pathlib import Path

import torch

from . import ENGINE_VERSION, checkpoint, hardware
from .conditions import Conditions
from .config import COMPILE_BLOCKS, is_whole, load_config
from .data import read_dataset
from .denoiser import Denoiser
from .drawing import PROMPT, Drawing
from .errors import EngineError, classify
from .families import adapter_for
from .journal import Journal
from .latents import cache_latents
from .protocol import (
    CHECKPOINT, DONE, ERROR, FAILED, FINISHED, PERIODS, RELEASED, SAMPLE, STARTED, STOP, STOPPED, TRAINING, WARNING, YIELD, YIELDED,
    Control, LossLog,
)
from .run_files import CONFIG_FILE, LOG_FILE, cache_root, render_dir
from .training import Trainer

LOG_FORMAT = "%(asctime)s %(levelname)s %(message)s"
ENDINGS = {STOP: STOPPED, YIELD: YIELDED}
CHECKPOINT_EVERY = "checkpoint_every"
SAMPLE_EVERY = "sample_every"
NOTHING_TO_SAVE = "no training step was made since the last checkpoint, so no checkpoint was written"
PERIODS_REFUSED = "the new periods were refused: checkpoints need a whole number of steps from 1, samples from 0"

logger = logging.getLogger(__name__)


class Ending(Exception):
    def __init__(self, status):
        super().__init__(status)
        self.status = status


class Job:
    def __init__(self, run_dir, state_dir):
        self.run_dir = run_dir
        self.state_dir = state_dir
        self.device = hardware.available()
        self.journal = Journal(state_dir, self.device)
        self.control = Control(state_dir)
        self.config = None
        self.adapter = None
        self.conditions = None
        self.drawing = None
        self.denoiser = None
        self.wanted = None

    @property
    def step(self):
        return self.journal.step

    def main(self):
        try:
            return self.conclude()
        finally:
            self.journal.close()

    def conclude(self):
        try:
            status = self.execute()
        except Ending as ending:
            status = ending.status
        except BaseException as exception:
            error = self.describe(exception)
            logger.error("run failed: %s", error.message, exc_info=exception)
            self.journal.emit(ERROR, **error.as_event())
            self.journal.emit(FINISHED, status=FAILED, step=self.step)
            return 1
        self.journal.note_memory()
        if status == YIELDED:
            self.release_models()
            self.journal.emit(RELEASED)
        logger.info("run %s at step %d", status, self.step)
        self.journal.emit(FINISHED, status=status, step=self.step)
        return 0

    def describe(self, exception):
        if isinstance(exception, torch.OutOfMemoryError) and self.config is not None:
            return hardware.out_of_memory(self.config, exception)
        return classify(exception)

    def release_models(self):
        self.denoiser = self.drawing = None
        hardware.release(self.device)

    def configure(self):
        self.config = load_config(self.run_dir / CONFIG_FILE)
        self.adapter = adapter_for(self.config)
        self.conditions = Conditions(self.config, self.adapter, self.device, self.journal)
        self.drawing = Drawing(self.config, self.adapter, self.conditions, self.device, self.journal, self.run_dir, self.end_if_asked)

    def announce(self, **fields):
        self.journal.emit(
            STARTED, run_id=self.config.run_id, family=self.config.family, engine_version=ENGINE_VERSION, pid=os.getpid(),
            device=self.device.type, **fields,
        )

    @property
    def cache_root(self):
        return cache_root(self.run_dir, self.config)

    def cache_texts(self, items):
        self.conditions.compute(items, self.cache_root, self.check_commands)
        self.check_commands()

    def check_commands(self):
        commands = self.control.poll()
        if PERIODS in commands:
            self.change_periods(commands[PERIODS] or {})
        if SAMPLE in commands:
            self.wanted = commands[SAMPLE] or {}
        if CHECKPOINT in commands and (self.denoiser is None or not self.save()):
            self.journal.emit(WARNING, message=NOTHING_TO_SAVE)
        self.end_on(commands)
        if self.wanted is not None and self.denoiser is not None:
            prompt = self.wanted.get(PROMPT)
            self.wanted = None
            self.render_samples(prompt if isinstance(prompt, str) and prompt.strip() else None)
            self.journal.enter(TRAINING)

    def end_on(self, commands):
        for command, status in ENDINGS.items():
            if command in commands:
                if self.denoiser is not None:
                    self.save()
                raise Ending(status)

    def end_if_asked(self, *_):
        self.end_on(self.control.poll(tuple(ENDINGS)))

    def change_periods(self, periods):
        checkpoints, samples = self.config.checkpoints, self.config.samples
        checkpoint_every = periods.get(CHECKPOINT_EVERY, checkpoints.every_steps)
        sample_every = periods.get(SAMPLE_EVERY, samples.every_steps)
        if not (is_whole(checkpoint_every) and checkpoint_every >= 1 and is_whole(sample_every) and sample_every >= 0):
            self.journal.emit(WARNING, message=PERIODS_REFUSED)
            return
        self.config = replace(
            self.config,
            checkpoints=replace(checkpoints, every_steps=checkpoint_every),
            samples=replace(samples, every_steps=sample_every),
        )
        logger.info("periods: checkpoints every %d steps, samples every %d steps", checkpoint_every, sample_every)

    def save(self):
        return False

    def render_samples(self, prompt=None, extra=0):
        self.drawing.draw(self.denoiser, self.sample_stem(), prompt, extra)


class Run(Job):
    def __init__(self, run_dir):
        super().__init__(run_dir, run_dir)
        self.loss_log = LossLog(run_dir)
        self.trainer = None
        self.saved_step = 0
        self.sampled_step = None

    def execute(self):
        self.configure()
        config, preset = self.config, self.config.memory_preset
        if preset.offloaded_blocks and preset.compile == COMPILE_BLOCKS:
            raise EngineError(
                "config",
                "memory_preset.offloaded_blocks: offloaded blocks cannot be compiled, set compile to off",
                {"key": "memory_preset.offloaded_blocks"},
            )
        items = read_dataset(config.dataset, config.buckets)
        self.adapter.accepts(config.weights.denoiser.path)
        self.trainer = Trainer(config, self.adapter, items, self.journal, self.loss_log)
        resumed_step, resumed_dir = checkpoint.latest_complete(self.run_dir) or (None, None)
        if resumed_dir is not None:
            self.trainer.resume(resumed_dir)
            self.saved_step = self.step
        self.loss_log.start(resumed_step)
        self.announce(card=hardware.card_name(self.device), resumed_step=resumed_step)
        logger.info("run %s started on %s at step %d", config.run_id, self.device.type, self.step)
        self.journal.start_beating()
        if not self.trainer.progress.finished:
            self.cache_texts(items)
            latents = self.cache_latents(items)
            self.prepare(latents)
            self.train(samples_first=resumed_step is None)
        return DONE

    @property
    def sampling(self):
        return self.config.samples.every_steps > 0

    def cache_latents(self, items):
        latents, self.drawing.vae = cache_latents(
            self.config, self.adapter, items, self.cache_root, self.device, self.journal, lambda: self.sampling, self.check_commands,
        )
        self.check_commands()
        return latents

    def prepare(self, latents):
        self.journal.enter(TRAINING)
        denoiser = Denoiser(self.config, self.adapter, self.device)
        self.trainer.attach(denoiser, self.conditions, latents)
        self.denoiser = denoiser

    def train(self, samples_first):
        trainer = self.trainer
        trainer.check_faces()
        if self.sampling and self.config.samples.at_start and samples_first:
            self.render_samples()
            self.journal.enter(TRAINING)
        self.check_commands()
        if self.config.memory_preset.compile == COMPILE_BLOCKS:
            trainer.compile()
        while not trainer.progress.finished:
            trainer.advance()
            last = trainer.progress.finished
            if self.step % self.config.checkpoints.every_steps == 0:
                self.save()
            if self.sampling and self.step % self.config.samples.every_steps == 0 and not last:
                self.render_samples()
                self.journal.enter(TRAINING)
            if not last:
                self.check_commands()
        self.save()
        if self.sampling and self.sampled_step != self.step:
            self.render_samples()

    def save(self):
        if self.saved_step == self.step:
            return False
        trainer = self.trainer
        lora_state, live_state = trainer.weights()
        path = checkpoint.write_checkpoint(
            self.run_dir, self.step, lora_state, trainer.optimizer.state_dict(), trainer.state(), live_state,
        )
        if not self.config.checkpoints.keep_optimizer:
            checkpoint.drop_older_resume_files(path)
        self.saved_step = self.step
        relative = path.relative_to(self.run_dir).as_posix()
        logger.info("checkpoint %s", relative)
        self.journal.emit(CHECKPOINT, step=self.step, path=relative)
        return True

    def sample_stem(self):
        return checkpoint.step_name(self.step)

    def render_samples(self, prompt=None, extra=0):
        with self.trainer.weights_to_show():
            super().render_samples(prompt, extra)
        self.sampled_step = self.step

    def release_models(self):
        self.trainer = None
        super().release_models()


class Render(Job):
    def __init__(self, run_dir, checkpoint_path, extra=0):
        super().__init__(run_dir, render_dir(run_dir, checkpoint_path))
        self.checkpoint_dir = run_dir / checkpoint_path
        self.extra = extra

    def execute(self):
        self.configure()
        self.adapter.accepts(self.config.weights.denoiser.path)
        lora_state = checkpoint.load_lora(self.checkpoint_dir)
        self.journal.step = checkpoint.steps_of(self.checkpoint_dir)[-1]
        self.announce(render=self.sample_stem())
        logger.info("render of %s started on %s", self.sample_stem(), self.device.type)
        self.journal.start_beating()
        self.cache_texts(())
        self.load_denoiser(lora_state)
        self.render_samples(extra=self.extra)
        return DONE

    def load_denoiser(self, lora_state):
        denoiser = Denoiser(self.config, self.adapter, self.device)
        denoiser.inject()
        denoiser.injection.load_state_dict(lora_state)
        denoiser.offload()
        self.denoiser = denoiser

    def sample_stem(self):
        return self.checkpoint_dir.name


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
        job = Run(run_dir) if render is None else Render(run_dir, render, extra)
        with log_file(job.state_dir):
            return job.main()
    except Exception:
        return 1
