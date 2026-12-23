from types import SimpleNamespace

import pytest
import torch

from engine.errors import EngineError
from engine.families import FAMILIES, adapter_for, get

from .test_engine_config import load_edited
from .weight_support import SDXL_CONTEXT, SDXL_DEPTHS, SDXL_DIM, SDXL_FFN, krea2_file, sdxl_entries, sdxl_file, write_header_file

UNET = "model.diffusion_model."


@pytest.fixture
def adapter():
    return get("sdxl")


def refusal(adapter, path):
    with pytest.raises(EngineError) as caught:
        adapter.layout(path)
    assert caught.value.error_class == "weights"
    assert caught.value.detail == {"file": path.name}
    return caught.value.message


@pytest.mark.parametrize("dtype, stored", [("F16", "fp16"), ("BF16", "bf16"), ("F32", "fp32")])
def test_a_checkpoint_has_ten_targets_for_each_block_and_two_for_each_stage(adapter, tmp_path, dtype, stored):
    path = sdxl_file(tmp_path / "sdxl.safetensors", dtype=dtype)

    layout = adapter.layout(path)

    assert layout.format == stored
    assert len(layout.targets) == 10 * sum(SDXL_DEPTHS.values()) + 2 * len(SDXL_DEPTHS) == 722
    found = {target.stems[0]: (target.in_features, target.out_features) for target in layout.targets}
    assert found["lora_unet_input_blocks_4_1_proj_in"] == (SDXL_DIM, SDXL_DIM)
    assert found["lora_unet_middle_block_1_transformer_blocks_9_attn2_to_k"] == (SDXL_CONTEXT, SDXL_DIM)
    assert found["lora_unet_output_blocks_5_1_transformer_blocks_1_ff_net_0_proj"] == (SDXL_DIM, 2 * SDXL_FFN)
    assert adapter.accepts(path) is None


def test_other_models_are_refused_with_the_reason(adapter, tmp_path):
    assert "is an inpainting or editing model" in refusal(adapter, sdxl_file(tmp_path / "inpaint.safetensors", channels=9))
    assert "is not an SDXL Base checkpoint" in refusal(adapter, sdxl_file(tmp_path / "refiner.safetensors", sizes=2560))
    assert "is not an SDXL Base checkpoint" in refusal(adapter, krea2_file(tmp_path / "krea.safetensors"))
    marked = sdxl_entries() | {"v_pred": ("F32", [1])}
    assert "predicts something else than the noise" in refusal(adapter, write_header_file(tmp_path / "v.safetensors", marked))


@pytest.mark.parametrize("gone, words", [
    ("conditioner.embedders.1.", "does not hold the text encoders"),
    ("first_stage_model.", "does not hold the autoencoder"),
    (f"{UNET}middle_block.1.transformer_blocks.9.", "has 9 transformer blocks in middle_block.1 instead of 10"),
    (f"{UNET}input_blocks.4.1.proj_in", "misses the weight of input_blocks.4.1.proj_in"),
])
def test_a_checkpoint_missing_a_part_is_refused_naming_it(adapter, tmp_path, gone, words):
    entries = {key: value for key, value in sdxl_entries().items() if not key.startswith(gone)}

    assert words in refusal(adapter, write_header_file(tmp_path / "gap.safetensors", entries))


def test_a_quantised_checkpoint_is_refused_and_a_mixed_one_is_named_after_its_widest_format(adapter, tmp_path):
    key = f"{UNET}input_blocks.4.1.proj_out.weight"
    quantised, mixed = (sdxl_entries() | {key: (dtype, [SDXL_DIM, SDXL_DIM])} for dtype in ("I8", "F32"))

    assert "stores input_blocks.4.1.proj_out as I8" in refusal(adapter, write_header_file(tmp_path / "int8.safetensors", quantised))
    assert adapter.layout(write_header_file(tmp_path / "mixed.safetensors", mixed)).format == "fp32"


def test_sdxl_is_offered_without_a_measured_memory_preset(adapter, tmp_path):
    assert "sdxl" in FAMILIES and adapter.memory_presets == ()
    for stored in adapter.formats:
        assert adapter_for(load_edited(tmp_path, ("family", "sdxl"), ("weights.denoiser.format", stored))) is adapter


def test_a_lokr_is_refused_because_the_core_cannot_load_it_on_sdxl(tmp_path):
    with pytest.raises(EngineError) as caught:
        adapter_for(load_edited(tmp_path, ("family", "sdxl"), ("weights.denoiser.format", "fp16"), ("lora.kind", "lokr")))

    assert caught.value.error_class == "config"
    assert caught.value.detail == {"key": "lora.kind"}


def test_a_latent_has_4_channels_and_an_eighth_of_each_side(adapter):
    assert adapter.latent_shape(SimpleNamespace(config=SimpleNamespace(in_channels=4)), 2, 1024, 768) == (2, 4, 128, 96)


def test_every_noise_step_of_the_model_can_be_drawn(adapter):
    from engine.families.sdxl import timesteps

    noise = SimpleNamespace(**adapter.noise, sigmas=())
    steps = timesteps(adapter.sample_sigmas(20000, torch.Generator().manual_seed(0), noise))

    assert steps.min() == 0 and steps.max() == 999
    assert steps.float().mean() == pytest.approx(499.5, abs=10)


def test_the_noise_added_is_the_one_the_model_is_told_after_the_rounding_of_its_format(adapter):
    from engine.families.sdxl import timesteps

    sigma = torch.arange(1, 1001) / 1000

    assert torch.equal(timesteps(sigma), timesteps(sigma.to(torch.bfloat16)))
    ones, zeros = torch.ones(1000, 1, 1, 1), torch.zeros(1000, 1, 1, 1)
    assert torch.equal(adapter.noisy_input(ones, zeros, sigma), adapter.noisy_input(ones, zeros, sigma.to(torch.bfloat16)))


def test_the_sampling_levels_go_down_from_the_highest_noise_to_none(adapter):
    levels = adapter.schedule(30, 1.0, (1, 4, 128, 128))

    assert len(levels) == 31 and (levels[:-1] > levels[1:]).all()
    assert levels[0].item() == pytest.approx(14.6146, abs=1e-3) and levels[-2].item() == pytest.approx(0.0292, abs=1e-4)
    assert levels[-1] == 0


def test_the_test_generation_gives_the_whole_checkpoint_once(adapter):
    form = adapter.load_test.form_data("c", "c", "c", "l")

    assert form["model"] == "model:c" and form["loras"][0]["model"] == "model:l"
    assert not {"diffusion_model", "text_encoder", "vae"} & set(form)


def test_the_export_names_the_architecture(adapter, tmp_path):
    config = load_edited(tmp_path, ("family", "sdxl"), ("weights.denoiser.format", "fp16"))

    assert adapter.export_metadata(config)["modelspec.architecture"] == "stable-diffusion-xl-v1-base"
