import logging

from . import hardware
from .captions import UNCONDITIONAL
from .protocol import SAMPLE, SAMPLING
from .run_files import SAMPLES_DIR, free_label, next_label, sample_name, sample_seed
from .sampling import denoise, samples_side, write_png

PROMPT = "prompt"
PROMPT_INDEX = "prompt_index"

logger = logging.getLogger(__name__)


class Drawing:
    def __init__(self, config, adapter, conditions, device, journal, run_dir, interrupt):
        self.config = config
        self.adapter = adapter
        self.conditions = conditions
        self.device = device
        self.journal = journal
        self.directory = run_dir / SAMPLES_DIR
        self.interrupt = interrupt
        self.vae = None

    def draw(self, denoiser, stem, prompt=None, extra=0):
        self.journal.enter(SAMPLING)
        self.directory.mkdir(exist_ok=True)
        jobs = self._run_jobs(stem, extra) if prompt is None else self._free_job(stem, prompt)
        self._prepare_vae()
        hardware.release(self.device)
        self.journal.count(0, len(jobs))
        listening = denoiser.module.register_forward_pre_hook(self.interrupt)
        detach = denoiser.attach_speed_lora()
        try:
            with denoiser.without_training_lora():
                self._draw_all(denoiser, stem, jobs)
        finally:
            detach()
            listening.remove()
        hardware.empty_cache(self.device)
        logger.info("samples rendered at step %d", self.journal.step)

    def _run_jobs(self, stem, extra):
        samples = self.config.samples
        count = len(samples.prompts)
        first = next_label(self.directory, stem, count) if extra else 0
        labels = range(first, first + extra) if extra else range(count)
        return [
            (label, samples.prompts[label % count], sample_seed(samples.seeds, label), {PROMPT_INDEX: label % count}) for label in labels
        ]

    def _free_job(self, stem, prompt):
        self.conditions.add(prompt)
        return [(free_label(self.directory, stem), prompt, self.config.samples.seeds[0], {PROMPT: prompt})]

    def _prepare_vae(self):
        if self.vae is None:
            self.vae = self.adapter.move(self.adapter.load_vae(self.config.weights.vae.path), hardware.CPU)
        if self.config.memory_preset.decode_on_cpu:
            self.vae = self.adapter.widen(self.vae)

    def _draw_all(self, denoiser, stem, jobs):
        samples = self.config.samples
        side = samples_side(self.config.buckets, samples)
        unconditional = self.conditions.batch([UNCONDITIONAL], denoiser.dtype)
        for done, (label, text, seed, fields) in enumerate(jobs, 1):
            latents = denoise(
                self.adapter, denoiser.module, self.conditions.batch([text], denoiser.dtype), unconditional, side, samples, seed,
            )
            hardware.release(self.device)
            name = sample_name(stem, label)
            write_png(self._decoded(latents), self.directory / name)
            self.journal.emit(SAMPLE, step=self.journal.step, path=f"{SAMPLES_DIR}/{name}", seed=seed, **fields)
            self.journal.count(done, len(jobs))

    def _decoded(self, latents):
        self.vae = self.adapter.move(self.vae, hardware.decode_device(self.config, self.device))
        pixels = self.adapter.decode(self.vae, latents)[0]
        self.vae = self.adapter.move(self.vae, hardware.CPU)
        return pixels
