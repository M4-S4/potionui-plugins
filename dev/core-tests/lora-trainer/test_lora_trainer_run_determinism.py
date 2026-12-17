import torch

from test_lora_trainer_moss_io import caption_encoder, vae_file  # noqa: F401
from test_lora_trainer_support import engine  # noqa: F401
from test_lora_trainer_tiny_run import SEED, denoiser_128, lora_weights, make_run, run  # noqa: F401

STEPS = 4
GLOBAL_SEED = 99


def trained(make_run, name, seed):
    run_dir = make_run(name, seed=seed, training__max_steps=STEPS)
    assert run(run_dir) == 0
    return lora_weights(run_dir, STEPS)


def same(first, second):
    return all(torch.equal(first[name], second[name]) for name in first)


def test_two_runs_with_the_same_seed_give_identical_lora_weights_whatever_the_global_random_state_and_another_seed_different_ones(make_run):
    first = trained(make_run, "first", SEED)
    torch.manual_seed(GLOBAL_SEED)
    assert same(trained(make_run, "second", SEED), first)
    assert not same(trained(make_run, "other", SEED + 1), first)
