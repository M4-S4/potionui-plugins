import math

import pytest
import torch

from engine.config import BF16
from engine.errors import EngineError
from engine.families import FAMILIES, adapter_for, get
from engine.families.flow import BlockChain
from engine.noise import time_shift

from .test_engine_config import load_edited
from .weight_support import KLEIN_DOUBLES, KLEIN_HIDDEN, KLEIN_MLP, KLEIN_SINGLES, klein_entries, klein_file, moss_file, write_header_file


@pytest.fixture
def adapter():
    return get("flux2_klein")


def refusal(adapter, path):
    with pytest.raises(EngineError) as caught:
        adapter.layout(path)
    assert caught.value.error_class == "weights"
    assert caught.value.detail == {"file": path.name}
    return caught.value.message


@pytest.mark.parametrize("prefix", ["", "diffusion_model.", "model.diffusion_model."])
def test_a_bf16_klein_file_has_a_target_for_each_projection_of_every_block_with_its_widths_and_loader_stem(adapter, tmp_path, prefix):
    path = write_header_file(tmp_path / "klein.safetensors", klein_entries(prefix=prefix))

    layout = adapter.layout(path)

    hidden, mlp = KLEIN_HIDDEN, KLEIN_MLP
    assert layout.format == BF16
    assert len(layout.targets) == KLEIN_DOUBLES * 8 + KLEIN_SINGLES * 2
    found = {target.stems: (target.in_features, target.out_features) for target in layout.targets}
    assert found[("lora_unet_double_blocks_0_img_attn_qkv",)] == (hidden, 3 * hidden)
    assert found[("lora_unet_double_blocks_1_txt_mlp_0",)] == (hidden, 2 * mlp)
    assert found[("lora_unet_double_blocks_1_txt_mlp_2",)] == (mlp, hidden)
    assert found[("lora_unet_single_blocks_2_linear1",)] == (hidden, 3 * hidden + 2 * mlp)
    assert found[("lora_unet_single_blocks_2_linear2",)] == (hidden + mlp, hidden)
    assert adapter.accepts(path) is None


def test_a_moss_file_is_refused_as_not_a_klein_model(adapter, tmp_path):
    assert "is not a FLUX.2 Klein diffusion model" in refusal(adapter, moss_file(tmp_path / "moss.safetensors"))


def test_a_file_with_a_distilled_guidance_input_is_refused(adapter, tmp_path):
    assert "guidance" in refusal(adapter, klein_file(tmp_path / "dev.safetensors", guidance=True))


def test_a_file_with_quantised_projections_is_refused_with_their_type(adapter, tmp_path):
    assert "as I8" in refusal(adapter, klein_file(tmp_path / "int8.safetensors", dtype="I8"))


def test_a_file_missing_a_single_block_in_the_middle_is_refused_naming_it(adapter, tmp_path):
    entries = {key: value for key, value in klein_entries().items() if not key.startswith("single_blocks.1.")}

    assert "misses single block 1 of its 3" in refusal(adapter, write_header_file(tmp_path / "gap.safetensors", entries))


def test_a_file_that_is_not_safetensors_is_refused(adapter, tmp_path):
    path = tmp_path / "junk.safetensors"
    path.write_bytes(b"junk")

    assert "is not a safetensors file" in refusal(adapter, path)


def test_klein_is_an_engine_family_not_yet_offered_and_reads_bf16_only(adapter, tmp_path):
    assert "flux2_klein" not in FAMILIES
    assert adapter.family == "flux2_klein" and adapter.formats == (BF16,) and adapter.memory_presets == ()
    config = load_edited(tmp_path, ("family", "flux2_klein"), ("weights.denoiser.format", "bf16"))
    assert adapter_for(config) is adapter
    with pytest.raises(EngineError):
        adapter_for(load_edited(tmp_path, ("family", "flux2_klein"), ("weights.denoiser.format", "int8_convrot")))


def test_the_block_chain_reads_and_replaces_blocks_across_both_lists_in_order():
    first, second = ["a", "b"], ["c", "d", "e"]
    chain = BlockChain(first, second)

    assert len(chain) == 5 and list(chain) == ["a", "b", "c", "d", "e"] and chain[2] == "c"
    chain[1] = "B"
    chain[4] = "E"
    assert first == ["a", "B"] and second == ["c", "d", "E"]
    with pytest.raises(IndexError):
        chain[5]


def test_the_sample_profiles_draw_the_base_model_with_guidance_and_the_export_names_the_architecture(adapter, tmp_path):
    assert all(profile["cfg"] > 1 for profile in adapter.sample_profiles.values())
    metadata = adapter.export_metadata(load_edited(tmp_path, ("family", "flux2_klein")))
    assert metadata["modelspec.architecture"] == "flux-2-klein-4b"
    assert metadata["modelspec.trigger_phrase"] == metadata["dataset.trigger"]
    assert metadata["noise.shift"] == "1.0"


@pytest.mark.parametrize("profile", ["faithful", "fast"])
def test_a_sample_profile_follows_the_noise_schedule_published_with_the_model_at_1024_pixels(adapter, profile):
    settings = adapter.sample_profiles[profile]
    tokens = (1024 // 16) ** 2
    at_200_steps, at_10_steps = 0.00016927 * tokens + 0.45666666, 8.73809524e-05 * tokens + 1.89833333
    slope = (at_200_steps - at_10_steps) / 190
    published = math.exp(at_200_steps + slope * (settings["steps"] - 200))
    middle = torch.tensor([0.5])

    assert time_shift(middle, settings["shift"]).item() == pytest.approx(time_shift(middle, published).item(), abs=1e-3)
