import math

import torch

from engine.errors import EngineError


def _adamw(parameters, cfg):
    return torch.optim.AdamW(parameters, lr=cfg.lr, weight_decay=cfg.weight_decay)


def _adafactor(parameters, cfg):
    try:
        from transformers.optimization import Adafactor
    except ImportError as error:
        raise EngineError("config", "the optimizer adafactor is not available on this installation", {"key": "optimizer.name"}) from error
    return Adafactor(
        parameters,
        lr=cfg.lr,
        scale_parameter=False,
        relative_step=False,
        warmup_init=False,
        weight_decay=cfg.weight_decay,
    )


OPTIMIZERS = {"adamw": _adamw, "adafactor": _adafactor}


def _warmup_factor(step, warmup_steps):
    return min(1.0, (step + 1) / warmup_steps) if warmup_steps else 1.0


def _constant(cfg, total_steps):
    return lambda step: 1.0


def _constant_with_warmup(cfg, total_steps):
    return lambda step: _warmup_factor(step, cfg.warmup_steps)


def _cosine(cfg, total_steps):
    if total_steps < 1:
        raise EngineError(
            "config", "training.max_steps: the cosine schedule needs a step limit of at least 1", {"key": "training.max_steps"}
        )
    decay_steps = max(1, total_steps - cfg.warmup_steps)

    def factor(step):
        if step < cfg.warmup_steps:
            return _warmup_factor(step, cfg.warmup_steps)
        return 0.5 * (1 + math.cos(math.pi * (step - cfg.warmup_steps) / decay_steps))

    return factor


SCHEDULES = {"constant": _constant, "constant_with_warmup": _constant_with_warmup, "cosine": _cosine}


def build_optimizer(parameters, cfg):
    return OPTIMIZERS[cfg.name](parameters, cfg)


def build_scheduler(optimizer, cfg, total_steps):
    return torch.optim.lr_scheduler.LambdaLR(optimizer, SCHEDULES[cfg.scheduler](cfg, total_steps))
