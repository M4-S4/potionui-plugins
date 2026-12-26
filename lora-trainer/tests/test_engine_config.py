import copy
import dataclasses
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from engine import CONFIG_SCHEMA
from engine.config import RunConfig, LoraFile, load_config
from engine.errors import EngineError

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
MISSING = object()
SHA = "a" * 64

EXAMPLE = {
    "schema": 1,
    "run_id": "01JFEXAMPLE",
    "seed": 20261216,
    "family": "moss_image",
    "weights": {
        "denoiser": {"model_id": "m1", "sha256": SHA, "format": "int8_convrot", "path": "/models/denoiser.safetensors"},
        "text_encoder": {"model_id": "m2", "sha256": "b" * 64, "path": "/models/text_encoder.safetensors"},
        "vae": {"model_id": "m3", "sha256": "c" * 64, "path": "/models/vae.safetensors"},
    },
    "dataset": {"version_dir": "/data/v1", "trigger": "zxq", "class_word": "woman", "caption_dropout": 0.0, "flip": False},
    "buckets": {"area": 1048576, "step": 64, "upscale": False},
    "lora": {"rank": 16, "alpha": 1.0, "targets": "default"},
    "noise": {
        "sampler": "truncated_logit_normal",
        "logit_mean": -1.09,
        "logit_std": 0.95,
        "cutoff": 0.95,
        "uniform_ratio": 0.01,
        "grid_steps": 1000,
    },
    "optimizer": {"name": "adamw", "lr": 1.0e-4, "weight_decay": 0.0, "scheduler": "constant"},
    "training": {"batch_size": 1, "grad_accumulation": 1, "max_steps": 1500, "max_hours": 0, "precision": "bf16"},
    "memory_preset": {
        "id": "moss-int8-12gb",
        "vram_gb": [11.5, 16],
        "ram_gb_min": 24,
        "gradient_checkpointing": "all",
        "offloaded_blocks": 0,
        "measured": None,
    },
    "checkpoints": {"every_steps": 250, "keep_optimizer": True},
    "samples": {
        "every_steps": 250,
        "steps": 50,
        "cfg": 3.0,
        "shift": 5.0,
        "prompts": ["zxq woman, portrait, studio light", "zxq woman, full body, street"],
        "seeds": [1, 2],
    },
}


def edited(*edits):
    document = copy.deepcopy(EXAMPLE)
    for dotted, value in edits:
        *parents, last = dotted.split(".")
        node = document
        for name in parents:
            node = node[name]
        if value is MISSING:
            del node[last]
        else:
            node[last] = value
    return document


def write(tmp_path, document):
    target = tmp_path / "run.yml"
    target.write_text(yaml.safe_dump(document), encoding="utf-8")
    return target


def load_edited(tmp_path, *edits):
    return load_config(write(tmp_path, edited(*edits)))


def test_the_example_run_file_loads_into_frozen_dataclasses(tmp_path):
    config = load_config(write(tmp_path, EXAMPLE))
    assert isinstance(config, RunConfig)
    assert config.run_id == "01JFEXAMPLE"
    assert config.seed == 20261216
    assert config.weights.denoiser.format == "int8_convrot"
    assert config.weights.vae.path == "/models/vae.safetensors"
    assert config.dataset.trigger == "zxq"
    assert config.buckets.area == 1048576
    assert config.lora.rank == 16
    assert config.noise.grid_steps == 1000
    assert config.optimizer.lr == 1.0e-4
    assert config.training.max_steps == 1500
    assert config.memory_preset.vram_gb == (11.5, 16.0)
    assert config.checkpoints.keep_optimizer is True
    assert config.samples.prompts == ("zxq woman, portrait, studio light", "zxq woman, full body, street")
    assert config.samples.seeds == (1, 2)
    with pytest.raises(dataclasses.FrozenInstanceError):
        config.seed = 1


def test_the_optional_keys_take_their_defaults_when_absent(tmp_path):
    config = load_edited(tmp_path, ("memory_preset.measured", MISSING))
    assert config.optimizer.warmup_steps == 0
    assert config.memory_preset.measured is None
    assert config.memory_preset.text_encoder_on_cpu is False
    assert config.memory_preset.decode_on_cpu is False
    assert config.memory_preset.compile == "off"
    assert config.memory_preset.unchecked_blocks == 0
    assert config.samples.profile is None
    assert config.samples.at_start is True
    assert config.samples.side is None
    assert config.samples.speed_lora is None
    assert config.memory_preset.text_encoder_gpu_min_free_mib is None
    assert config.cache_dir is None
    assert config.lora.anchor_weight == 0.0
    assert config.lora.rank_by_sigma is None
    assert (config.lora.kind, config.lora.factor) == ("lora", -1)
    assert (config.training.loss_mask, config.training.face_loss) == (1.0, 1.0)
    assert config.buckets.extra_areas == ()
    assert config.training.preservation == 0.0
    assert config.training.training_lora is None
    assert config.training.preservation_every == 1
    assert config.training.ema_decay == 0.0
    assert config.training.preservation_area is None
    assert config.lora.compute == "float32"


def test_the_optional_keys_are_kept_when_present(tmp_path):
    config = load_edited(
        tmp_path, ("optimizer.warmup_steps", 25), ("memory_preset.measured", {"peak_vram_gb": 11.9}), ("memory_preset.text_encoder_on_cpu", True),
        ("cache_dir", "/data/cache"), ("memory_preset.decode_on_cpu", True), ("memory_preset.compile", "blocks"),
        ("memory_preset.unchecked_blocks", 2), ("samples.profile", "fast"), ("samples.at_start", False),
        ("samples.side", 768), ("samples.speed_lora", {"model_id": "m9", "sha256": "a" * 64, "strength": 0.5, "path": "/models/turbo.safetensors"}),
        ("cache_dir", "/data/cache"), ("memory_preset.text_encoder_gpu_min_free_mib", 9500), ("lora.anchor_weight", 2), ("lora.rank_by_sigma", 4), ("training.loss_mask", 0), ("training.face_loss", 0.2), ("buckets.extra_areas", [589824]), ("training.preservation", 1), ("training.preservation_every", 6), ("training.ema_decay", 0.98),
        ("training.preservation_area", 262144), ("lora.kind", "lokr"), ("lora.factor", 16),
        ("training.training_lora", {"model_id": "m8", "sha256": "b" * 64, "strength": 1.0, "path": "/models/adapter.safetensors"}),
    )
    assert config.training.training_lora == LoraFile(model_id="m8", sha256="b" * 64, strength=1.0, path="/models/adapter.safetensors")
    assert config.training.preservation_area == 262144
    assert (config.lora.kind, config.lora.factor) == ("lokr", 16)
    assert config.training.preservation == 1.0
    assert config.training.preservation_every == 6
    assert config.training.ema_decay == 0.98
    assert config.buckets.extra_areas == (589824,)
    assert (config.training.loss_mask, config.training.face_loss) == (0.0, 0.2)
    assert config.lora.rank_by_sigma == 4
    assert config.lora.anchor_weight == 2.0
    assert config.samples.speed_lora == LoraFile(model_id="m9", sha256="a" * 64, strength=0.5, path="/models/turbo.safetensors")
    assert (config.samples.profile, config.samples.at_start, config.samples.side) == ("fast", False, 768)
    assert config.cache_dir == "/data/cache"
    assert config.memory_preset.decode_on_cpu is True
    assert config.memory_preset.compile == "blocks"
    assert config.memory_preset.unchecked_blocks == 2
    assert config.optimizer.warmup_steps == 25
    assert config.memory_preset.measured == {"peak_vram_gb": 11.9}
    assert config.memory_preset.text_encoder_on_cpu is True
    assert config.memory_preset.text_encoder_gpu_min_free_mib == 9500


def test_an_integer_is_accepted_where_a_float_is_expected_and_stored_as_a_float(tmp_path):
    config = load_edited(tmp_path, ("lora.alpha", 2), ("optimizer.lr", 1), ("samples.cfg", 4))
    assert (config.lora.alpha, config.optimizer.lr, config.samples.cfg) == (2.0, 1.0, 4.0)
    assert all(type(value) is float for value in (config.lora.alpha, config.optimizer.lr, config.samples.cfg))


@pytest.mark.parametrize(
    "path",
    ["D:\\models\\x.safetensors", "D:/models/x.safetensors", "\\\\server\\share\\x.safetensors", "//server/share/x.safetensors"],
)
def test_absolute_paths_of_any_platform_are_accepted_and_stored_as_given(tmp_path, path):
    config = load_edited(tmp_path, ("weights.vae.path", path), ("dataset.version_dir", path))
    assert config.weights.vae.path == path
    assert config.dataset.version_dir == path


REFUSALS = [
    pytest.param((("extra", 1),), "extra", id="unknown_top_level_key"),
    pytest.param((("lora.extra", 1),), "lora.extra", id="unknown_nested_key"),
    pytest.param((("weights.vae.extra", 1),), "weights.vae.extra", id="unknown_deeply_nested_key"),
    pytest.param((("run_id", MISSING),), "run_id", id="missing_top_level_key"),
    pytest.param((("lora.rank", MISSING),), "lora.rank", id="missing_nested_key"),
    pytest.param((("weights.vae", MISSING),), "weights.vae", id="missing_section"),
    pytest.param((("noise.cutoff", MISSING),), "noise.cutoff", id="missing_float_key"),
    pytest.param((("lora.rank", "16"),), "lora.rank", id="string_for_int"),
    pytest.param((("lora.rank", True),), "lora.rank", id="bool_for_int"),
    pytest.param((("lora.rank", 16.5),), "lora.rank", id="float_for_int"),
    pytest.param((("lora.alpha", True),), "lora.alpha", id="bool_for_float"),
    pytest.param((("lora.alpha", "1"),), "lora.alpha", id="string_for_float"),
    pytest.param((("seed", True),), "seed", id="bool_for_seed"),
    pytest.param((("dataset.flip", 1),), "dataset.flip", id="int_for_bool"),
    pytest.param((("buckets.upscale", "no"),), "buckets.upscale", id="string_for_bool"),
    pytest.param((("checkpoints.keep_optimizer", None),), "checkpoints.keep_optimizer", id="none_for_bool"),
    pytest.param((("dataset.trigger", 5),), "dataset.trigger", id="int_for_string"),
    pytest.param((("weights", "x"),), "weights", id="string_for_section"),
    pytest.param((("samples.prompts", "abc"),), "samples.prompts", id="string_for_list"),
    pytest.param((("samples.prompts", ["ok", 3]),), "samples.prompts", id="int_among_prompts"),
    pytest.param((("samples.seeds", [1, True]),), "samples.seeds", id="bool_among_seeds"),
    pytest.param((("memory_preset.vram_gb", [16]),), "memory_preset.vram_gb", id="one_vram_bound"),
    pytest.param((("memory_preset.vram_gb", [True, 16]),), "memory_preset.vram_gb", id="bool_vram_bound"),
    pytest.param((("memory_preset.measured", 5),), "memory_preset.measured", id="int_for_measured"),
    pytest.param((("memory_preset.text_encoder_on_cpu", "yes"),), "memory_preset.text_encoder_on_cpu", id="string_for_text_encoder_on_cpu"),
    pytest.param((("memory_preset.text_encoder_on_cpu", 1),), "memory_preset.text_encoder_on_cpu", id="int_for_text_encoder_on_cpu"),
    pytest.param((("memory_preset.decode_on_cpu", "yes"),), "memory_preset.decode_on_cpu", id="string_for_decode_on_cpu"),
    pytest.param((("memory_preset.compile", "max"),), "memory_preset.compile", id="unknown_compile"),
    pytest.param((("memory_preset.compile", True),), "memory_preset.compile", id="bool_for_compile"),
    pytest.param((("memory_preset.unchecked_blocks", -1),), "memory_preset.unchecked_blocks", id="negative_unchecked_blocks"),
    pytest.param((("memory_preset.unchecked_blocks", True),), "memory_preset.unchecked_blocks", id="bool_unchecked_blocks"),
    pytest.param((("memory_preset.unchecked_blocks", 1.5),), "memory_preset.unchecked_blocks", id="fractional_unchecked_blocks"),
    pytest.param((("samples.profile", ""),), "samples.profile", id="empty_profile"),
    pytest.param((("samples.at_start", "no"),), "samples.at_start", id="string_for_at_start"),
    pytest.param((("samples.side", 0),), "samples.side", id="zero_side"),
    pytest.param((("samples.speed_lora", {"model_id": "m9", "sha256": "a" * 64, "strength": 0}),), "samples.speed_lora.strength", id="zero_speed_strength"),
    pytest.param((("samples.speed_lora", {"model_id": "m9", "sha256": "short", "strength": 1.0}),), "samples.speed_lora.sha256", id="bad_speed_sha"),
    pytest.param((("training.training_lora", {"model_id": "m8", "sha256": "b" * 64, "strength": 0}),), "training.training_lora.strength", id="zero_training_strength"),
    pytest.param((("samples.side", "768"),), "samples.side", id="string_side"),
    pytest.param((("memory_preset.text_encoder_gpu_min_free_mib", 0),), "memory_preset.text_encoder_gpu_min_free_mib", id="zero_free_mib"),
    pytest.param((("memory_preset.text_encoder_gpu_min_free_mib", 9.5),), "memory_preset.text_encoder_gpu_min_free_mib", id="real_free_mib"),
    pytest.param((("schema", 2),), "schema", id="wrong_schema"),
    pytest.param((("schema", True),), "schema", id="bool_schema"),
    pytest.param((("weights.vae.path", "models/vae.safetensors"),), "weights.vae.path", id="relative_posix_path"),
    pytest.param((("weights.denoiser.path", "C:relative\\x"),), "weights.denoiser.path", id="drive_relative_path"),
    pytest.param((("dataset.version_dir", "data"),), "dataset.version_dir", id="relative_version_dir"),
    pytest.param((("cache_dir", "cache"),), "cache_dir", id="relative_cache_dir"),
    pytest.param((("weights.vae.sha256", "abc"),), "weights.vae.sha256", id="short_sha256"),
    pytest.param((("weights.vae.sha256", "A" * 64),), "weights.vae.sha256", id="uppercase_sha256"),
    pytest.param((("weights.vae.sha256", "g" * 64),), "weights.vae.sha256", id="non_hex_sha256"),
    pytest.param((("optimizer.name", "sgd"),), "optimizer.name", id="unknown_optimizer"),
    pytest.param((("optimizer.scheduler", "linear"),), "optimizer.scheduler", id="unknown_scheduler"),
    pytest.param((("lora.targets", "attention"),), "lora.targets", id="unknown_targets"),
    pytest.param((("noise.sampler", "uniform"),), "noise.sampler", id="unknown_sampler"),
    pytest.param((("training.precision", "fp16"),), "training.precision", id="unknown_precision"),
    pytest.param((("memory_preset.gradient_checkpointing", "some"),), "memory_preset.gradient_checkpointing", id="unknown_checkpointing"),
    pytest.param((("run_id", ""),), "run_id", id="empty_run_id"),
    pytest.param((("family", ""),), "family", id="empty_family"),
    pytest.param((("dataset.trigger", ""),), "dataset.trigger", id="empty_trigger"),
    pytest.param((("dataset.class_word", ""),), "dataset.class_word", id="empty_class_word"),
    pytest.param((("weights.text_encoder.model_id", ""),), "weights.text_encoder.model_id", id="empty_model_id"),
    pytest.param((("memory_preset.id", ""),), "memory_preset.id", id="empty_preset_id"),
    pytest.param((("seed", -1),), "seed", id="negative_seed"),
    pytest.param((("dataset.caption_dropout", 1.0),), "dataset.caption_dropout", id="caption_dropout_of_one"),
    pytest.param((("dataset.caption_dropout", -0.1),), "dataset.caption_dropout", id="negative_caption_dropout"),
    pytest.param((("buckets.area", 0),), "buckets.area", id="zero_area"),
    pytest.param((("buckets.step", 0),), "buckets.step", id="zero_step"),
    pytest.param((("buckets.step", 40),), "buckets.step", id="step_not_a_multiple_of_16"),
    pytest.param((("lora.rank", 0),), "lora.rank", id="zero_rank"),
    pytest.param((("lora.alpha", 0),), "lora.alpha", id="zero_alpha"),
    pytest.param((("lora.anchor_weight", -0.5),), "lora.anchor_weight", id="negative_anchor_weight"),
    pytest.param((("lora.kind", "loha"),), "lora.kind", id="unknown_lora_kind"),
    pytest.param((("lora.compute", "fp16"),), "lora.compute", id="unknown_lora_compute"),
    pytest.param((("lora.compute", "model"), ("lora.kind", "lokr")), "lora.compute", id="lokr_in_the_model_precision"),
    pytest.param((("training.preservation_area", 0),), "training.preservation_area", id="zero_preservation_area"),
    pytest.param((("lora.factor", 1),), "lora.factor", id="factor_of_one"),
    pytest.param((("lora.factor", 0),), "lora.factor", id="factor_of_zero"),
    pytest.param((("lora.anchor_weight", True),), "lora.anchor_weight", id="bool_anchor_weight"),
    pytest.param((("lora.rank_by_sigma", 0),), "lora.rank_by_sigma", id="zero_rank_floor"),
    pytest.param((("training.loss_mask", 1.5),), "training.loss_mask", id="loss_mask_above_one"),
    pytest.param((("training.face_loss", 1.5),), "training.face_loss", id="face_loss_above_one"),
    pytest.param((("buckets.extra_areas", [0]),), "buckets.extra_areas", id="zero_extra_area"),
    pytest.param((("training.preservation", -1),), "training.preservation", id="negative_preservation"),
    pytest.param((("training.ema_decay", 1.0),), "training.ema_decay", id="ema_decay_of_one"),
    pytest.param((("training.ema_decay", -0.1),), "training.ema_decay", id="negative_ema_decay"),
    pytest.param((("training.preservation_every", 0),), "training.preservation_every", id="zero_preservation_interval"),
    pytest.param((("buckets.extra_areas", 589824),), "buckets.extra_areas", id="extra_areas_not_a_list"),
    pytest.param((("buckets.extra_areas", [589824, 589824]),), "buckets.extra_areas", id="repeated_extra_area"),
    pytest.param((("buckets.area", 589824), ("buckets.extra_areas", [589824])), "buckets.extra_areas", id="extra_area_equal_to_area"),
    pytest.param((("training.loss_mask", -0.1),), "training.loss_mask", id="negative_loss_mask"),
    pytest.param((("lora.rank_by_sigma", 2.5),), "lora.rank_by_sigma", id="real_rank_floor"),
    pytest.param((("lora.rank", 8), ("lora.rank_by_sigma", 9)), "lora.rank_by_sigma", id="rank_floor_above_rank"),
    pytest.param((("noise.logit_std", 0),), "noise.logit_std", id="zero_logit_std"),
    pytest.param((("noise.logit_mean", float("nan")),), "noise.logit_mean", id="nan_logit_mean"),
    pytest.param((("noise.cutoff", 0),), "noise.cutoff", id="zero_cutoff"),
    pytest.param((("noise.cutoff", 1.5),), "noise.cutoff", id="cutoff_above_one"),
    pytest.param((("noise.uniform_ratio", 1.5),), "noise.uniform_ratio", id="uniform_ratio_above_one"),
    pytest.param((("noise.uniform_ratio", -0.1),), "noise.uniform_ratio", id="negative_uniform_ratio"),
    pytest.param((("noise.grid_steps", 0),), "noise.grid_steps", id="zero_grid_steps"),
    pytest.param((("noise.shift", 0),), "noise.shift", id="zero_noise_shift"),
    pytest.param((("noise.sampler", "fixed_grid"),), "noise.sigmas", id="fixed_grid_without_sigmas"),
    pytest.param((("noise.sampler", "fixed_grid"), ("noise.sigmas", [0.5, 1.2])), "noise.sigmas", id="fixed_grid_sigma_above_one"),
    pytest.param((("noise.sampler", "fixed_grid"), ("noise.sigmas", [0.5, 0])), "noise.sigmas", id="fixed_grid_sigma_zero"),
    pytest.param((("noise.sigmas", [0.5]),), "noise.sigmas", id="sigmas_without_fixed_grid"),
    pytest.param((("optimizer.lr", 0),), "optimizer.lr", id="zero_learning_rate"),
    pytest.param((("optimizer.weight_decay", -1),), "optimizer.weight_decay", id="negative_weight_decay"),
    pytest.param((("optimizer.warmup_steps", -1),), "optimizer.warmup_steps", id="negative_warmup"),
    pytest.param((("training.batch_size", 0),), "training.batch_size", id="zero_batch_size"),
    pytest.param((("training.grad_accumulation", 0),), "training.grad_accumulation", id="zero_accumulation"),
    pytest.param((("training.max_steps", -1),), "training.max_steps", id="negative_max_steps"),
    pytest.param((("training.max_hours", -1),), "training.max_hours", id="negative_max_hours"),
    pytest.param((("training.max_steps", 0), ("training.max_hours", 0)), "training.max_steps", id="both_limits_at_zero"),
    pytest.param((("memory_preset.vram_gb", [16, 11.5]),), "memory_preset.vram_gb", id="vram_bounds_reversed"),
    pytest.param((("memory_preset.ram_gb_min", -1),), "memory_preset.ram_gb_min", id="negative_ram"),
    pytest.param((("memory_preset.offloaded_blocks", -1),), "memory_preset.offloaded_blocks", id="negative_offloaded_blocks"),
    pytest.param((("checkpoints.every_steps", 0),), "checkpoints.every_steps", id="zero_checkpoint_interval"),
    pytest.param((("samples.every_steps", -1),), "samples.every_steps", id="negative_sample_interval"),
    pytest.param((("samples.steps", 0),), "samples.steps", id="zero_sample_steps"),
    pytest.param((("samples.cfg", 0.5),), "samples.cfg", id="cfg_below_one"),
    pytest.param((("samples.shift", 0),), "samples.shift", id="zero_shift"),
    pytest.param((("samples.prompts", ["ok", ""]),), "samples.prompts", id="empty_prompt"),
    pytest.param((("samples.seeds", [1, -2]),), "samples.seeds", id="negative_sample_seed"),
    pytest.param((("samples.seeds", [1]),), "samples.seeds", id="prompts_and_seeds_of_different_lengths"),
]


def test_a_lora_can_be_computed_in_the_precision_of_the_model(tmp_path):
    assert load_edited(tmp_path, ("lora.compute", "model")).lora.compute == "model"


def test_a_run_file_without_shift_or_sigmas_keeps_the_noise_it_had_and_a_fixed_grid_reads_its_sigmas(tmp_path):
    plain = load_edited(tmp_path)
    grid = load_edited(tmp_path, ("noise.sampler", "fixed_grid"), ("noise.sigmas", [1, 0.5]), ("noise.shift", 2))

    assert (plain.noise.shift, plain.noise.sigmas) == (1.0, ())
    assert (grid.noise.sampler, grid.noise.sigmas, grid.noise.shift) == ("fixed_grid", (1.0, 0.5), 2.0)


@pytest.mark.parametrize(("edits", "key"), REFUSALS)
def test_a_broken_run_file_is_refused_with_the_dotted_key(tmp_path, edits, key):
    with pytest.raises(EngineError) as caught:
        load_edited(tmp_path, *edits)
    error = caught.value
    assert error.error_class == "config"
    assert key in error.message
    assert error.detail == {"key": key}


def test_a_wrong_schema_names_both_the_found_and_the_supported_values(tmp_path):
    with pytest.raises(EngineError) as caught:
        load_edited(tmp_path, ("schema", 7))
    assert caught.value.error_class == "config"
    assert "7" in caught.value.message
    assert str(CONFIG_SCHEMA) in caught.value.message


def test_a_top_level_that_is_not_a_mapping_is_refused(tmp_path):
    with pytest.raises(EngineError) as caught:
        load_config(write(tmp_path, ["schema", 1]))
    assert caught.value.error_class == "config"
    assert "mapping" in caught.value.message


def test_unreadable_yaml_is_refused(tmp_path):
    target = tmp_path / "run.yml"
    target.write_text("schema: [1\nrun_id: {", encoding="utf-8")
    with pytest.raises(EngineError) as caught:
        load_config(target)
    assert caught.value.error_class == "config"
    assert str(target) in caught.value.message


def test_a_missing_file_is_refused_with_its_path(tmp_path):
    target = tmp_path / "absent.yml"
    with pytest.raises(EngineError) as caught:
        load_config(target)
    assert caught.value.error_class == "config"
    assert str(target) in caught.value.message


def test_importing_the_config_module_does_not_import_torch():
    script = f"import sys; sys.path.insert(0, {str(PLUGIN_ROOT)!r}); import engine.config; print('torch' in sys.modules)"
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, check=True)
    assert result.stdout.strip() == "False"
