import math
import sys

import pytest
import torch

from engine.config import OptimizerConfig
from engine.errors import EngineError
from engine.optim import build_optimizer, build_scheduler

BASE_LR = 0.1


def settings(**changes):
    values = {"name": "adamw", "lr": BASE_LR, "weight_decay": 0.0, "scheduler": "constant", "warmup_steps": 0}
    values.update(changes)
    return OptimizerConfig(**values)


def toy_parameter():
    parameter = torch.nn.Parameter(torch.ones(4))
    parameter.grad = torch.full((4,), 0.5)
    return parameter


def learning_rates(cfg, total_steps):
    optimizer = build_optimizer([toy_parameter()], cfg)
    scheduler = build_scheduler(optimizer, cfg, total_steps)
    seen = []
    for _ in range(total_steps):
        seen.append(optimizer.param_groups[0]["lr"])
        optimizer.step()
        scheduler.step()
    return seen


def test_adamw_is_built_with_the_configured_rate_and_weight_decay_and_moves_a_parameter():
    parameter = toy_parameter()
    optimizer = build_optimizer([parameter], settings(lr=0.01, weight_decay=0.2))
    assert isinstance(optimizer, torch.optim.AdamW)
    assert optimizer.param_groups[0]["lr"] == 0.01
    assert optimizer.param_groups[0]["weight_decay"] == 0.2
    optimizer.step()
    assert not torch.equal(parameter.detach(), torch.ones(4))


def test_adafactor_is_built_with_the_configured_rate_and_takes_a_step():
    parameter = toy_parameter()
    optimizer = build_optimizer([parameter], settings(name="adafactor", lr=0.01, weight_decay=0.1))
    assert optimizer.param_groups[0]["lr"] == 0.01
    assert optimizer.param_groups[0]["weight_decay"] == 0.1
    assert optimizer.param_groups[0]["relative_step"] is False
    optimizer.step()
    assert not torch.equal(parameter.detach(), torch.ones(4))


def test_adafactor_missing_from_the_installation_is_a_config_error(monkeypatch):
    monkeypatch.setitem(sys.modules, "transformers.optimization", None)
    with pytest.raises(EngineError) as caught:
        build_optimizer([toy_parameter()], settings(name="adafactor"))
    assert caught.value.error_class == "config"
    assert "adafactor" in caught.value.message
    assert "not available" in caught.value.message


def test_the_constant_schedule_keeps_the_rate_at_every_step():
    assert learning_rates(settings(), 6) == pytest.approx([BASE_LR] * 6)


def test_the_scheduler_is_a_lambda_scheduler_on_the_given_optimizer():
    optimizer = build_optimizer([toy_parameter()], settings())
    scheduler = build_scheduler(optimizer, settings(), 5)
    assert isinstance(scheduler, torch.optim.lr_scheduler.LambdaLR)
    assert scheduler.optimizer is optimizer


def test_the_warmup_schedule_starts_above_zero_reaches_the_rate_and_holds_it():
    rates = learning_rates(settings(scheduler="constant_with_warmup", warmup_steps=4), 10)
    assert rates[0] == pytest.approx(BASE_LR / 4)
    assert rates[1] == pytest.approx(BASE_LR / 2)
    assert rates[3] == pytest.approx(BASE_LR)
    assert rates[5] == pytest.approx(BASE_LR)
    assert rates[9] == pytest.approx(BASE_LR)


def test_the_warmup_schedule_without_warmup_steps_is_constant():
    assert learning_rates(settings(scheduler="constant_with_warmup"), 4) == pytest.approx([BASE_LR] * 4)


def test_the_cosine_schedule_warms_up_then_decays_towards_zero():
    rates = learning_rates(settings(scheduler="cosine", warmup_steps=4), 10)
    assert rates[0] == pytest.approx(BASE_LR / 4)
    assert rates[3] == pytest.approx(BASE_LR)
    assert rates[4] == pytest.approx(BASE_LR)
    assert rates[7] == pytest.approx(BASE_LR * 0.5)
    assert rates[9] == pytest.approx(BASE_LR * 0.5 * (1 + math.cos(math.pi * 5 / 6)))
    assert all(rate > 0 for rate in rates)


def test_the_cosine_schedule_without_warmup_starts_at_the_full_rate():
    rates = learning_rates(settings(scheduler="cosine"), 8)
    assert rates[0] == pytest.approx(BASE_LR)
    assert rates[4] == pytest.approx(BASE_LR * 0.5)
    assert rates == sorted(rates, reverse=True)


def test_the_cosine_schedule_of_one_step_does_not_divide_by_zero():
    assert learning_rates(settings(scheduler="cosine", warmup_steps=3), 1) == pytest.approx([BASE_LR / 3])


def test_the_cosine_schedule_with_no_total_steps_is_a_config_error():
    optimizer = build_optimizer([toy_parameter()], settings(scheduler="cosine"))
    with pytest.raises(EngineError) as caught:
        build_scheduler(optimizer, settings(scheduler="cosine"), 0)
    assert caught.value.error_class == "config"
    assert caught.value.message.startswith("training.max_steps:")
    assert caught.value.detail == {"key": "training.max_steps"}
