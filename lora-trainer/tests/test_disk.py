import dataclasses
from types import SimpleNamespace

import pytest
import torch
import yaml
from torch import nn

from backend import disk
from engine import checkpoint, optim
from engine.config import load_config
from engine.families import get
from engine.lora import inject

from .test_engine_config import EXAMPLE

PUBLISHED = {"dim": 3072, "ffn_dim": 8192, "depth": 42}
SMALL = {"dim": 256, "ffn_dim": 512, "depth": 2}
PROJECTIONS = ("qkv", "o", "ffn_up_gate", "ffn_down")
PUBLISHED_RANK = 16
MEASURED_LORA_BYTES = 148.6e6
MEASURED_LORA_PRECISION = 0.002
SMALL_RANK = 8
FILE_FACTOR = 1.5
STEPS = 1800


class ShapedBlock(nn.Module):
    def __init__(self):
        super().__init__()
        self.proj = nn.ModuleDict({name: nn.Identity() for name in PROJECTIONS})


class ShapedDenoiser(nn.Module):
    def __init__(self, dim, ffn_dim, depth):
        super().__init__()
        self.cfg = SimpleNamespace(dim=dim, ffn_dim=ffn_dim, in_channels=get("moss_image").footprint.latent_channels)
        self.layers = nn.ModuleList(ShapedBlock() for _ in range(depth))

    def forward(self, x, sigma, context, attention_mask=None, skip_layers=None):
        return x


def targets(shape):
    return get("moss_image").lora_targets(ShapedDenoiser(**shape))


@pytest.fixture
def config(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(EXAMPLE), encoding="utf-8")
    return load_config(path)


def edited(config, **sections):
    return dataclasses.replace(
        config, **{name: dataclasses.replace(getattr(config, name), **changes) for name, changes in sections.items()}
    )


def items(count=17):
    return [SimpleNamespace(caption=f"zxq woman, picture {index}", bucket=(1024, 1024), variants=()) for index in range(count)]


def written_checkpoint(tmp_path, shape, rank, optimizer_name, config):
    injection = inject(targets(shape), rank, 1.0)
    optimizer = optim.build_optimizer(injection.parameters(), dataclasses.replace(config.optimizer, name=optimizer_name))
    for parameter in injection.parameters():
        parameter.grad = torch.ones_like(parameter)
    optimizer.step()
    return checkpoint.write_checkpoint(tmp_path, 1, injection.state_dict(), optimizer.state_dict(), {})


def test_the_lora_file_of_rank_16_on_the_published_moss_image_shape_is_the_measured_one():
    estimated = disk.lora_file_bytes(targets(PUBLISHED), PUBLISHED_RANK)

    assert MEASURED_LORA_BYTES <= estimated <= MEASURED_LORA_BYTES * (1 + MEASURED_LORA_PRECISION)


@pytest.mark.parametrize("optimizer_name", ["adamw", "adafactor"])
def test_the_checkpoint_files_are_bounded_by_the_estimate(tmp_path, config, optimizer_name):
    path = written_checkpoint(tmp_path, SMALL, SMALL_RANK, optimizer_name, config)
    lora = (path / checkpoint.LORA_FILE).stat().st_size
    state = (path / checkpoint.OPTIMIZER_FILE).stat().st_size

    estimated_lora = disk.lora_file_bytes(targets(SMALL), SMALL_RANK)
    estimated_state = disk.optimizer_file_bytes(targets(SMALL), SMALL_RANK, optimizer_name)

    assert lora <= estimated_lora <= lora * FILE_FACTOR
    assert state <= estimated_state <= state * FILE_FACTOR


def test_keeping_the_optimizer_of_every_checkpoint_costs_one_optimizer_file_per_extra_checkpoint(config):
    kept = disk.estimate_run_bytes(edited(config, checkpoints={"every_steps": 300, "keep_optimizer": True}, training={"max_steps": STEPS}), items(), targets(SMALL), get("moss_image").footprint)
    dropped = disk.estimate_run_bytes(edited(config, checkpoints={"every_steps": 300, "keep_optimizer": False}, training={"max_steps": STEPS}), items(), targets(SMALL), get("moss_image").footprint)

    assert kept.checkpoints - dropped.checkpoints == 5 * disk.optimizer_file_bytes(targets(SMALL), config.lora.rank, "adamw")


def test_an_averaged_run_costs_one_more_lora_file_beside_each_kept_optimizer(config):
    def checkpoints(keep_optimizer, ema_decay):
        changed = edited(config, checkpoints={"every_steps": 300, "keep_optimizer": keep_optimizer}, training={"max_steps": STEPS, "ema_decay": ema_decay})
        return disk.estimate_run_bytes(changed, items(), targets(SMALL), get("moss_image").footprint).checkpoints

    lora = disk.lora_file_bytes(targets(SMALL), config.lora.rank)
    assert checkpoints(False, 0.98) - checkpoints(False, 0.0) == lora
    assert checkpoints(True, 0.98) - checkpoints(True, 0.0) == STEPS // 300 * lora


def test_a_run_that_ends_between_two_intervals_still_writes_its_last_checkpoint(config):
    def checkpoints(steps):
        changed = edited(config, checkpoints={"every_steps": 300, "keep_optimizer": True}, training={"max_steps": steps})
        return disk.estimate_run_bytes(changed, items(), targets(SMALL), get("moss_image").footprint).checkpoints

    assert checkpoints(1000) == checkpoints(1200)
    assert checkpoints(900) < checkpoints(901)


def test_samples_are_counted_at_step_zero_at_each_interval_and_at_the_end(config):
    def samples(every):
        changed = edited(config, samples={"every_steps": every}, training={"max_steps": STEPS})
        return disk.estimate_run_bytes(changed, items(), targets(SMALL), get("moss_image").footprint).samples

    assert samples(0) == 0
    assert samples(600) == 2 * samples(STEPS)


def test_samples_before_training_left_out_take_one_render_less(config):
    def samples(at_start):
        changed = edited(config, samples={"every_steps": STEPS, "at_start": at_start}, training={"max_steps": STEPS})
        return disk.estimate_run_bytes(changed, items(), targets(SMALL), get("moss_image").footprint).samples

    assert samples(False) * 2 == samples(True)


def test_smaller_samples_take_less_room_than_the_training_side(config):
    def samples(side):
        changed = edited(config, samples={"every_steps": STEPS, "side": side}, training={"max_steps": STEPS})
        return disk.estimate_run_bytes(changed, items(), targets(SMALL), get("moss_image").footprint).samples

    assert samples(768) < samples(None) == samples(1024)


def test_flipped_images_double_the_latent_cache(config):
    def latents(flip):
        changed = edited(config, dataset={"flip": flip}, training={"max_steps": STEPS})
        return disk.estimate_run_bytes(changed, items(), targets(SMALL), get("moss_image").footprint).latent_cache

    assert latents(True) == 2 * latents(False)


def test_each_caption_variant_adds_one_cached_text_and_a_repeated_one_adds_none(config):
    def text_cache(listed):
        return disk.estimate_run_bytes(edited(config, training={"max_steps": STEPS}), listed, targets(SMALL), get("moss_image").footprint).text_cache

    plain = items(2)
    varied = [SimpleNamespace(caption=item.caption, bucket=item.bucket, variants=(f"{item.caption}, smiling",)) for item in plain]
    repeated = [SimpleNamespace(caption=item.caption, bucket=item.bucket, variants=(item.caption,)) for item in plain]
    one_more = text_cache(plain[:1] + varied[1:]) - text_cache(plain)

    assert one_more > 0
    assert text_cache(varied) - text_cache(plain) == pytest.approx(2 * one_more, rel=0.05)
    assert text_cache(repeated) == text_cache(plain)


def test_preservation_caches_each_caption_once_more_without_the_trigger_word(config):
    def text_cache(preservation):
        changed = edited(config, dataset={"trigger": "zxq"}, training={"max_steps": STEPS, "preservation": preservation})
        return disk.estimate_run_bytes(changed, items(2), targets(SMALL), get("moss_image").footprint).text_cache

    without_trigger = [SimpleNamespace(caption=f"woman, picture {index}", bucket=(1024, 1024), variants=()) for index in range(2)]
    plain = disk.estimate_run_bytes(edited(config, training={"max_steps": STEPS}), items(2), targets(SMALL), get("moss_image").footprint)
    alone = disk.estimate_run_bytes(edited(config, training={"max_steps": STEPS}), without_trigger, targets(SMALL), get("moss_image").footprint)
    fixed = disk.estimate_run_bytes(edited(config, training={"max_steps": STEPS}), [], targets(SMALL), get("moss_image").footprint).text_cache

    assert text_cache(0.0) == plain.text_cache
    assert text_cache(1.0) == plain.text_cache + alone.text_cache - fixed


def test_the_total_adds_every_part(config):
    estimate = disk.estimate_run_bytes(edited(config, training={"max_steps": STEPS}), items(), targets(SMALL), get("moss_image").footprint)

    assert estimate.total == estimate.text_cache + estimate.latent_cache + estimate.checkpoints + estimate.samples + estimate.logs


def test_a_run_limited_by_hours_only_has_no_disk_estimate(config):
    with pytest.raises(ValueError, match="max_steps"):
        disk.estimate_run_bytes(edited(config, training={"max_steps": 0, "max_hours": 2.0}), items(), targets(SMALL), get("moss_image").footprint)


def test_used_bytes_add_the_files_under_a_folder_and_a_missing_folder_uses_nothing(tmp_path):
    (tmp_path / "a" / "b").mkdir(parents=True)
    (tmp_path / "a" / "one.bin").write_bytes(b"x" * 10)
    (tmp_path / "a" / "b" / "two.bin").write_bytes(b"x" * 32)

    assert disk.used_bytes(tmp_path / "a") == 42
    assert disk.used_bytes(tmp_path / "missing") == 0


def test_free_bytes_are_those_of_the_nearest_existing_folder(tmp_path):
    free = disk.free_bytes(tmp_path / "not" / "yet")

    assert isinstance(free, int)
    assert 0 < free
    assert not (tmp_path / "not").exists()
