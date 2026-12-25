from dataclasses import fields
from types import SimpleNamespace

import pytest
import torch

from engine.config import BF16, INT8_CONVROT, Noise
from engine.errors import EngineError
from engine.families import FAMILIES, adapter_for, get

from .test_engine_config import load_edited
from .weight_support import IDEOGRAM_DEPTH, IDEOGRAM_DIM, IDEOGRAM_FFN, ideogram_entries, ideogram_file, krea2_file, write_header_file


@pytest.fixture
def adapter():
    return get("ideogram4")


def refusal(adapter, path):
    with pytest.raises(EngineError) as caught:
        adapter.layout(path)
    assert caught.value.error_class == "weights"
    assert caught.value.detail == {"file": path.name}
    return caught.value.message


@pytest.mark.parametrize("prefix", ["", "diffusion_model.", "model.diffusion_model."])
def test_a_bf16_file_has_five_targets_for_each_block_and_none_in_its_modulation(adapter, tmp_path, prefix):
    path = ideogram_file(tmp_path / "ideogram.safetensors", prefix=prefix)

    layout = adapter.layout(path)

    assert layout.format == BF16
    assert len(layout.targets) == 5 * IDEOGRAM_DEPTH
    found = {target.stems: (target.in_features, target.out_features) for target in layout.targets}
    assert found[("lora_unet_layers_2_attention_qkv",)] == (IDEOGRAM_DIM, 3 * IDEOGRAM_DIM)
    assert found[("lora_unet_layers_0_feed_forward_w2",)] == (IDEOGRAM_FFN, IDEOGRAM_DIM)
    assert not [stems for stems in found if "adaln" in stems[0]]
    assert adapter.accepts(path) is None


def test_an_int8_file_is_read_as_int8_and_refused_without_its_descriptor(adapter, tmp_path):
    assert adapter.layout(ideogram_file(tmp_path / "a.safetensors", dtype="I8")).format == INT8_CONVROT
    assert "without its quantisation descriptor" in refusal(adapter, ideogram_file(tmp_path / "b.safetensors", dtype="I8", descriptor=False))


def test_the_older_model_a_split_file_and_another_family_are_refused(adapter, tmp_path):
    assert "is the older Ideogram 4.0" in refusal(adapter, ideogram_file(tmp_path / "older.safetensors", older=True))
    assert "stores qkv in three parts" in refusal(adapter, ideogram_file(tmp_path / "split.safetensors", split=True))
    assert "is not an Ideogram diffusion model" in refusal(adapter, krea2_file(tmp_path / "krea.safetensors"))


@pytest.mark.parametrize("gone, words", [
    ("layers.1.", "misses main block 1 of its 3"),
    ("layers.", "has no main block"),
    ("layers.0.attention.o", "misses the weight of layers.0.attention.o"),
])
def test_a_file_missing_a_block_or_a_projection_is_refused_naming_it(adapter, tmp_path, gone, words):
    entries = {key: value for key, value in ideogram_entries().items() if not key.startswith(gone)}

    assert words in refusal(adapter, write_header_file(tmp_path / "gap.safetensors", entries))


def test_ideogram_is_offered_and_reads_json_captions(adapter, tmp_path):
    assert "ideogram4" in FAMILIES
    assert adapter.caption_style == "json"
    for stored in (BF16, INT8_CONVROT):
        assert adapter_for(load_edited(tmp_path, ("family", "ideogram4"), ("weights.denoiser.format", stored))) is adapter


def test_a_latent_has_128_channels_and_a_sixteenth_of_each_side(adapter):
    module = SimpleNamespace(params=SimpleNamespace(in_channels=128))

    assert adapter.latent_shape(module, 2, 1024, 768) == (2, 128, 64, 48)


def test_the_noise_steps_keep_the_ends_of_the_published_schedule_and_stay_higher_on_a_larger_picture(adapter):
    small, large = (adapter.schedule(12, 1.0, (1, 128, side, side)) for side in (32, 64))

    assert len(small) == 13
    assert small[0].item() == pytest.approx(0.99988, abs=1e-5) and small[-1].item() == pytest.approx(0.00055, abs=1e-5)
    assert (small[:-1] > small[1:]).all()
    assert (large[1:-1] > small[1:-1]).all()


def test_the_test_generation_leaves_out_the_steps_the_preset_fixes(adapter):
    form = adapter.load_test.form_data("d", "t", "v", "l")

    assert "steps" not in form and "cfg" not in form
    assert form["diffusion_model"] == "model:d"


def test_the_export_names_the_architecture(adapter, tmp_path):
    assert adapter.export_metadata(load_edited(tmp_path, ("family", "ideogram4")))["modelspec.architecture"] == "ideogram-4.6"


def test_a_run_trains_mostly_at_the_high_noise_where_the_samples_get_their_colours(adapter):
    drawn = adapter.sample_sigmas(20_000, torch.Generator().manual_seed(0), Noise(**{field.name: adapter.noise.get(field.name, field.default) for field in fields(Noise)}))

    assert drawn.median() > 0.7
    assert (drawn < 0.5).float().mean() == pytest.approx(0.16, abs=0.01)
