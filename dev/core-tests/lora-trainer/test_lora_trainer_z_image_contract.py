import importlib

import pytest
import torch
from safetensors.torch import save_file

from scripts.preset_render import load_all_presets
from src.features.forms.binding import bind_form
from src.features.models.form_refs import make_model_ref
from src.platform.runtime.native import engine as native_engine
from src.platform.runtime.native.arch.z_image.model import ZImageDiT
from src.platform.runtime.native.detect.registry import match_model_spec
from src.platform.runtime.native.kernels import disable_weight_init, pick_operations
from src.platform.runtime.native.lora.apply import apply_loras
from src.platform.runtime.native.lora.key_mapping import map_lora_keys
from src.platform.runtime.native.text_encoders import tokenization
from src.platform.runtime.native.text_encoders.qwen3 import Qwen3Model
from src.platform.runtime.native.vae.ae_2d import AutoEncoder2D
from test_lora_trainer_support import engine  # noqa: F401
from tests.platform.runtime.native._quant_layouts import convrot_descriptor, descriptor_blob, reference_quantize_convrot

DIM, FFN, TEXT, CHANNELS, REFINERS, DEPTH = 256, 128, 48, 16, 1, 2
TINY = {
    "image_model": "lumina2", "z_image_modulation": True, "in_channels": CHANNELS, "dim": DIM, "cap_feat_dim": TEXT, "n_layers": DEPTH,
    "n_refiner_layers": REFINERS, "n_heads": 4, "n_kv_heads": 4, "intermediate_size": FFN, "axes_dims": (32, 16, 16), "patch_size": 2,
}
BLOCKS = 2 * REFINERS + DEPTH
TARGETS = BLOCKS * 5
RANK = 4
GROUP_SIZE = 16
SIGMA = torch.tensor([0.6])
TOLERANCE = {"rtol": 1e-4, "atol": 1e-5}
FLUX_AUTOENCODER = {
    "vae_type": "flux_ae", "latent_channels": CHANNELS, "in_channels": 3, "out_channels": 3,
    "key_layout": "ldm", "has_quant_conv": False, "has_batchnorm": False,
}
MODELS = {"denoiser": "denoiser-id", "text_encoder": "encoder-id", "vae": "vae-id"}


def filled(module, scale, seed=0):
    generator = torch.Generator().manual_seed(seed)
    with torch.no_grad():
        for name, parameter in module.named_parameters():
            if "norm" in name and name.endswith(("weight", "scale")):
                parameter.copy_(torch.rand(parameter.shape, generator=generator) + 0.5)
            else:
                parameter.copy_(torch.randn(parameter.shape, generator=generator) * scale)
    return module.eval().requires_grad_(False)


def tiny_z_image(seed=0):
    return filled(ZImageDiT.from_config(TINY, pick_operations(torch.float32, torch.float32)), 0.05, seed)


def tiny_inputs(seed=0, batch=1, side=8, length=5):
    generator = torch.Generator().manual_seed(seed)
    return torch.randn(batch, CHANNELS, side, side, generator=generator), torch.randn(batch, length, TEXT, generator=generator)


@pytest.fixture
def adapter(engine):
    return importlib.import_module("engine.families").get("z_image")


@pytest.fixture
def tiny_files(engine, monkeypatch):
    io = importlib.import_module("engine.families.z_image_io")
    monkeypatch.setattr(io, "WIDTH", DIM)
    monkeypatch.setattr(native_engine, "detect_unet_config", lambda state, metadata: dict(TINY))


def conditioning(context, lengths=None):
    lengths = lengths or [context.shape[1]] * context.shape[0]
    mask = torch.arange(context.shape[1])[None] < torch.tensor(lengths)[:, None]
    return importlib.import_module("engine.families").Conditioning(context, mask)


def inject_everywhere(adapter, model, seed=0, std=0.2, kind="lora"):
    injection = importlib.import_module("engine.lora").inject(adapter.lora_targets(model), RANK, 2.0, kind=kind, factor=4)
    generator = torch.Generator().manual_seed(seed)
    with torch.no_grad():
        for parameter in injection.parameters():
            parameter.copy_(torch.randn(parameter.shape, generator=generator) * std)
    return injection


def write(path, tensors):
    save_file({key: value.contiguous() for key, value in tensors.items()}, str(path))
    return path


def denoiser_state(quantised):
    state = {key: value.to(torch.bfloat16) for key, value in tiny_z_image().state_dict().items()}
    if quantised:
        for key in [key for key in state if key.startswith("layers.") and ("attention." in key or "feed_forward." in key) and "norm" not in key]:
            stem = key.removesuffix(".weight")
            codes, scale = reference_quantize_convrot(state.pop(key).float(), GROUP_SIZE)
            state |= {key: codes, f"{stem}.weight_scale": scale, f"{stem}.comfy_quant": descriptor_blob(convrot_descriptor(GROUP_SIZE))}
    return state


def test_the_targets_are_the_attention_and_feed_forward_projections_of_every_block_with_the_widths_of_the_model(adapter):
    model = tiny_z_image()
    found = {target.stems[0]: (target.in_features, target.out_features) for target in adapter.lora_targets(model)}

    assert len(found) == TARGETS
    assert found["lora_unet_layers_1_attention_qkv"] == (DIM, 3 * DIM)
    assert found["lora_unet_context_refiner_0_feed_forward_w2"] == (FFN, DIM)
    assert list(adapter.blocks(model)) == [*model.noise_refiner, *model.context_refiner, *model.layers]


@pytest.mark.parametrize("kind", ["lora", "lokr"])
def test_the_core_loader_maps_every_exported_key_and_reproduces_the_trained_model(adapter, kind):
    model = tiny_z_image()
    injection = inject_everywhere(adapter, model, kind=kind)
    x, context = tiny_inputs()
    with torch.no_grad():
        trained = adapter.forward(model, x, SIGMA, conditioning(context))
        base = tiny_z_image()(x, SIGMA, context)
    state = injection.state_dict()

    mapped, unmatched = map_lora_keys(state, tiny_z_image())
    merged = tiny_z_image()
    patched, missed = apply_loras(merged, [(state, 1.0)])
    with torch.no_grad():
        reproduced = merged(x, SIGMA, context)

    assert unmatched == [] and missed == []
    assert len(mapped) == TARGETS and patched == TARGETS
    assert (trained - base).abs().max() > 1e-2
    torch.testing.assert_close(reproduced, trained, **TOLERANCE)


def test_checkpointed_blocks_give_the_same_gradients_and_every_lora_pair_has_one(adapter):
    memory = importlib.import_module("engine.memory")

    def gradients(checkpointed):
        model = tiny_z_image()
        injection = inject_everywhere(adapter, model, std=0.05)
        restore = memory.enable_checkpointing(adapter.blocks(model)) if checkpointed else None
        assert all(isinstance(block, memory.CheckpointedBlock) == checkpointed for block in (*model.noise_refiner, *model.context_refiner, *model.layers))
        latents, context = tiny_inputs()
        noise = torch.randn(latents.shape, generator=torch.Generator().manual_seed(1))
        output = adapter.forward(model, adapter.noisy_input(latents, noise, SIGMA), SIGMA, conditioning(context))
        torch.nn.functional.mse_loss(output, adapter.target(latents, noise)).backward()
        if restore:
            restore()
        assert all(parameter.grad is None for parameter in model.parameters() if not parameter.requires_grad)
        return [parameter.grad.clone() for parameter in injection.parameters()]

    plain, checked = gradients(False), gradients(True)
    assert all(gradient.abs().sum() > 0 for gradient in plain)
    for left, right in zip(plain, checked, strict=True):
        torch.testing.assert_close(left, right)


def test_the_sign_of_the_target_is_the_velocity_the_core_sampler_integrates(adapter):
    latents, noise = torch.zeros(1, CHANNELS, 4, 4), torch.ones(1, CHANNELS, 4, 4)
    noisy = adapter.noisy_input(latents + 3, noise, SIGMA)

    denoised = noisy - SIGMA * adapter.target(latents + 3, noise)

    torch.testing.assert_close(denoised, latents + 3)


def test_a_batch_of_captions_of_different_lengths_gives_what_each_gives_alone(adapter):
    model = tiny_z_image()
    x, context = tiny_inputs(batch=2, length=40)
    sigma = torch.tensor([0.3, 0.8])
    with torch.no_grad():
        together = adapter.forward(model, x, sigma, conditioning(context, [5, 40]))
        alone = [model(x[:1], sigma[:1], context[:1, :5]), model(x[1:], sigma[1:], context[1:])]
        padded = model(x[:1], sigma[:1], context[:1])

    torch.testing.assert_close(together, torch.cat(alone), **TOLERANCE)
    assert (padded - together[:1]).abs().max() > 1e-4


def test_a_sample_is_the_same_for_the_same_seed_and_changes_with_the_guidance(adapter):
    model = tiny_z_image()
    _, context = tiny_inputs()
    cond, uncond = conditioning(context), conditioning(torch.zeros(1, 3, TEXT))
    shape = adapter.latent_shape(model, 1, 64, 64)

    first, again, unguided = (adapter.sample(model, cond, uncond, shape, 4, cfg, 3.0, 7) for cfg in (4.0, 4.0, 1.0))

    assert shape == first.shape == (1, CHANNELS, 8, 8)
    torch.testing.assert_close(first, again)
    assert (first - unguided).abs().max() > 1e-4


@pytest.mark.parametrize("quantised", [False, True])
def test_a_denoiser_file_is_loaded_by_the_core_frozen_and_its_loras_receive_gradients(adapter, tiny_files, tmp_path, quantised):
    path = write(tmp_path / "z.safetensors", denoiser_state(quantised))
    layout = adapter.layout(path)

    model = adapter.load_denoiser(path)
    injection = inject_everywhere(adapter, model, std=0.05)
    x, context = tiny_inputs()
    output = adapter.forward(model, x.to(model.compute_dtype), SIGMA, conditioning(context.to(model.compute_dtype)))
    output.float().square().mean().backward()

    assert layout.format == ("int8_convrot" if quantised else "bf16")
    assert {target.stems for target in layout.targets} == {(key.rsplit(".", 2)[0],) for key in injection.state_dict() if key.endswith("lora_down.weight")}
    assert {parameter.dtype for name, parameter in model.named_parameters() if "layers.0.attention.qkv" in name and not parameter.requires_grad} == {
        torch.int8 if quantised else torch.bfloat16}
    assert all(parameter.grad is not None and torch.isfinite(parameter.grad).all() for parameter in injection.parameters())


def test_the_latents_are_scaled_as_the_core_scales_them_for_this_model_and_decode_undoes_it(adapter, tmp_path):
    settings = match_model_spec(TINY).latent_format
    source = filled(AutoEncoder2D.from_config(FLUX_AUTOENCODER, disable_weight_init), 0.02)
    vae = adapter.load_vae(write(tmp_path / "ae.safetensors", source.state_dict()))
    pixels = torch.rand(1, 3, 32, 32, generator=torch.Generator().manual_seed(0)) * 2 - 1
    with torch.no_grad():
        raw = vae.module.encode(pixels)
        shown = vae.module.decode(raw).clamp(-1, 1)

    latents = adapter.encode_images(vae, pixels)

    assert latents.shape == (1, CHANNELS, 4, 4)
    torch.testing.assert_close(latents, (raw - settings["shift_factor"]) * settings["scale_factor"])
    torch.testing.assert_close(adapter.decode(vae, latents), shown, **TOLERANCE)


class WordTokenizer:
    def __call__(self, texts, device="cpu"):
        rows = [[len(word) for word in text.split()] for text in texts]
        length = max(map(len, rows))
        ids = torch.tensor([row + [0] * (length - len(row)) for row in rows], device=device)
        return ids, torch.tensor([[1] * len(row) + [0] * (length - len(row)) for row in rows], device=device)


def text_encoder_file(path, hidden):
    module = filled(Qwen3Model.from_config(
        {"hidden_size": hidden, "intermediate_size": 32, "num_layers": 3, "num_hidden_layers": 3, "vocab_size": 30}, disable_weight_init,
    ), 0.02)
    return write(path, {key: value.to(torch.bfloat16) for key, value in module.state_dict().items()})


def test_the_text_encoder_gives_the_layer_before_the_last_and_not_the_three_layers_of_the_other_family(adapter, tmp_path, monkeypatch):
    monkeypatch.setattr(tokenization, "ZImageTokenizer", WordTokenizer)

    encoder = adapter.load_text_encoder(text_encoder_file(tmp_path / "te.safetensors", 2560))
    captions = adapter.encode_captions(encoder, ["a red cat", "dog"])

    assert encoder.role == "z_image_qwen3"
    assert captions.context.shape == (2, 3, adapter.footprint.text_width)
    assert captions.mask.tolist() == [[True, True, True], [True, False, False]]


def test_the_wider_text_encoder_of_the_same_kind_is_refused(adapter, tmp_path, monkeypatch):
    monkeypatch.setattr(tokenization, "ZImageTokenizer", WordTokenizer)
    with pytest.raises(importlib.import_module("engine.errors").EngineError) as caught:
        adapter.load_text_encoder(text_encoder_file(tmp_path / "te.safetensors", 4096))
    assert "is not the Z-Image text encoder" in caught.value.message


def test_the_template_of_the_core_tokenizer_adds_the_tokens_the_disk_estimate_counts(adapter):
    ids, _ = tokenization.ZImageTokenizer()([""])

    assert ids.shape[1] == adapter.footprint.template_tokens


def test_the_load_test_fills_the_z_image_preset_the_core_ships(adapter, tmp_path):
    recipe = adapter.load_test
    preset = {preset.id: preset for preset in load_all_presets(include_plugins=False)[0]}[recipe.preset_id]
    form = recipe.form_data(**MODELS, lora="lora-id")

    bound = bind_form(preset, recipe.mode, form_name=None, raw_form_data=form, user_id=None, storage_dir=str(tmp_path))

    assert preset.name == recipe.preset_name
    assert [bound.values[name] for name in ("speed_profile", "steps", "cfg", "resolution")] == ["custom", 4, 4.0, "512x512"]
    assert bound.values["loras"] == [{"model": make_model_ref("lora-id"), "strength": 1.0}]
    assert not [name for name in form if name in bound.stripped or name in bound.admin_pinned]
