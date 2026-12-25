import importlib

import pytest
import torch
from safetensors.torch import load_file, save_file

from scripts.preset_render import load_all_presets
from src.features.forms.binding import bind_form
from src.features.models.form_refs import make_model_ref
from src.platform.runtime.native.arch.anima.model import Anima
from src.platform.runtime.native.detect.registry import match_model_spec
from src.platform.runtime.native.kernels import disable_weight_init, pick_operations
from src.platform.runtime.native.lora.apply import apply_loras
from src.platform.runtime.native.lora.key_mapping import map_lora_keys
from src.platform.runtime.native.text_encoders import tokenization
from src.platform.runtime.native.text_encoders.qwen3 import Qwen3Model
from src.platform.runtime.native.vae import causal_3d
from test_lora_trainer_moss_io import caption_encoder, vae_file  # noqa: F401
from test_lora_trainer_support import SMALL_VOCABULARY, LightEncoder, engine, with_small_vocabulary  # noqa: F401
from test_lora_trainer_tiny_run import cache_files, checkpoint_steps, denoiser_128, events, finished, lora_weights, make_run, of_type, run  # noqa: F401
from tests.platform.runtime.native._quant_layouts import convrot_descriptor, descriptor_blob, reference_quantize_convrot

DIM, HEADS, TEXT, CHANNELS, DEPTH, FFN = 256, 4, 1024, 16, 2, 1024
TINY = {
    "image_model": "anima", "in_channels": CHANNELS, "out_channels": CHANNELS, "model_channels": DIM, "num_blocks": DEPTH, "num_heads": HEADS,
    "crossattn_emb_channels": TEXT, "patch_spatial": 2, "patch_temporal": 1, "concat_padding_mask": True, "mlp_ratio": 4.0,
    "adaln_lora_dim": 16, "llm_num_layers": 1, "llm_num_heads": 16,
}
TARGETS = DEPTH * 10
RANK = 4
GROUP_SIZE = 16
SIGMA = torch.tensor([0.6])
TOLERANCE = {"rtol": 1e-4, "atol": 1e-5}
MODELS = {"denoiser": "denoiser-id", "text_encoder": "encoder-id", "vae": "vae-id"}


def filled(module, scale, seed=0):
    generator = torch.Generator().manual_seed(seed)
    with torch.no_grad():
        for name, parameter in module.named_parameters():
            if "norm" in name or name.endswith("gamma"):
                parameter.copy_(torch.rand(parameter.shape, generator=generator) + 0.5)
            else:
                parameter.copy_(torch.randn(parameter.shape, generator=generator) * scale)
    return module.eval().requires_grad_(False)


def tiny_anima(seed=0):
    model = Anima.from_config(TINY, pick_operations(torch.float32, torch.float32))
    model.post_load()
    return filled(model, 0.05, seed)


def caption(length=5, tokens=(9, 0, 700, 1), seed=0):
    return {"context": torch.randn(length, TEXT, generator=torch.Generator().manual_seed(seed)), "tokens": torch.tensor(tokens)}


def latents_of(batch=1, seed=0):
    return torch.randn(batch, CHANNELS, 8, 8, generator=torch.Generator().manual_seed(seed))


def conditioning(*rows):
    return importlib.import_module("engine.families").pack(rows or (caption(),))


def as_the_core_calls_it(model, x, sigma, row):
    ids = row["tokens"][None]
    return model(x.unsqueeze(2), sigma, row["context"][None], t5xxl_ids=ids, t5xxl_weights=torch.ones(ids.shape)).squeeze(2)


@pytest.fixture
def adapter(engine):
    return importlib.import_module("engine.families").get("anima")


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
    state = {key: value.to(torch.bfloat16) for key, value in tiny_anima().state_dict().items()}
    if quantised:
        for key in [key for key in state if key.startswith("blocks.") and ("_attn." in key or ".mlp." in key) and "norm" not in key and "adaln" not in key]:
            stem = key.removesuffix(".weight")
            codes, scale = reference_quantize_convrot(state.pop(key).float(), GROUP_SIZE)
            state |= {key: codes, f"{stem}.weight_scale": scale, f"{stem}.comfy_quant": descriptor_blob(convrot_descriptor(GROUP_SIZE))}
    return state


def test_the_model_reads_the_captions_as_the_generator_of_the_core_gives_them(adapter):
    model = tiny_anima()
    rows = caption(3, (4, 1)), caption(9, (8, 6, 2, 1), seed=1)
    x, sigma = latents_of(2), torch.tensor([0.3, 0.8])
    with torch.no_grad():
        together = adapter.forward(model, x, sigma, conditioning(*rows))
        alone = [as_the_core_calls_it(model, x[index:index + 1], sigma[index:index + 1], row) for index, row in enumerate(rows)]
        other = as_the_core_calls_it(model, x[:1], sigma[:1], {**rows[0], "tokens": torch.tensor([5, 1])})

    torch.testing.assert_close(together, torch.cat(alone), **TOLERANCE)
    assert (other - together[:1]).abs().max() > 1e-5


@pytest.mark.parametrize("kind", ["lora", "lokr"])
def test_the_core_loader_maps_every_exported_key_and_reproduces_the_trained_model(adapter, kind):
    model = tiny_anima()
    injection = inject_everywhere(adapter, model, kind=kind)
    x, row = latents_of(), caption()
    with torch.no_grad():
        trained = adapter.forward(model, x, SIGMA, conditioning(row))
        base = as_the_core_calls_it(tiny_anima(), x, SIGMA, row)
    state = injection.state_dict()

    mapped, unmatched = map_lora_keys(state, tiny_anima())
    merged = tiny_anima()
    patched, missed = apply_loras(merged, [(state, 1.0)])
    with torch.no_grad():
        reproduced = as_the_core_calls_it(merged, x, SIGMA, row)

    assert unmatched == [] and missed == []
    assert len(mapped) == TARGETS and patched == TARGETS
    assert (trained - base).abs().max() > 1e-2
    torch.testing.assert_close(reproduced, trained, **TOLERANCE)


def test_checkpointed_blocks_give_the_same_gradients_and_only_the_loras_have_one(adapter):
    memory = importlib.import_module("engine.memory")

    def gradients(checkpointed):
        model = tiny_anima()
        injection = inject_everywhere(adapter, model, std=0.05)
        restore = memory.enable_checkpointing(adapter.blocks(model)) if checkpointed else None
        assert all(isinstance(block, memory.CheckpointedBlock) == checkpointed for block in model.blocks)
        latents = latents_of()
        noise = torch.randn(latents.shape, generator=torch.Generator().manual_seed(1))
        output = adapter.forward(model, adapter.noisy_input(latents, noise, SIGMA), SIGMA, conditioning())
        torch.nn.functional.mse_loss(output, adapter.target(latents, noise)).backward()
        if restore:
            restore()
        assert all(parameter.grad is None for parameter in model.parameters() if not parameter.requires_grad)
        return [parameter.grad.clone() for parameter in injection.parameters()]

    plain, checked = gradients(False), gradients(True)
    assert all(gradient.abs().sum() > 0 for gradient in plain)
    for left, right in zip(plain, checked, strict=True):
        torch.testing.assert_close(left, right)


def test_a_sample_is_the_same_for_the_same_seed_and_changes_with_the_guidance(adapter):
    model = tiny_anima()
    cond, uncond = conditioning(), conditioning(caption(1, (1,), seed=3))
    shape = adapter.latent_shape(model, 1, 64, 64)

    first, again, unguided = (adapter.sample(model, cond, uncond, shape, 4, cfg, 3.0, 7) for cfg in (4.5, 4.5, 1.0))

    assert shape == first.shape == (1, CHANNELS, 8, 8)
    torch.testing.assert_close(first, again)
    assert (first - unguided).abs().max() > 1e-4


@pytest.mark.parametrize("quantised", [False, True])
def test_a_denoiser_file_is_loaded_by_the_core_frozen_and_its_loras_receive_gradients(adapter, tmp_path, quantised):
    path = write(tmp_path / "anima.safetensors", denoiser_state(quantised))
    layout = adapter.layout(path)

    model = adapter.load_denoiser(path)
    injection = inject_everywhere(adapter, model, std=0.05)
    output = adapter.forward(model, latents_of().to(model.compute_dtype), SIGMA, conditioning().to("cpu", model.compute_dtype))
    output.float().square().mean().backward()

    assert layout.format == ("int8_convrot" if quantised else "bf16")
    assert {target.stems for target in layout.targets} == {(key.rsplit(".", 2)[0],) for key in injection.state_dict() if key.endswith("lora_down.weight")}
    assert {parameter.dtype for name, parameter in model.named_parameters() if "blocks.0.mlp.layer1" in name and "llm" not in name and not parameter.requires_grad} == {
        torch.int8 if quantised else torch.bfloat16}
    assert all(parameter.grad is not None and torch.isfinite(parameter.grad).all() for parameter in injection.parameters())


@pytest.fixture
def small_autoencoder(monkeypatch):
    monkeypatch.setattr(causal_3d, "_DIM", 8)
    return filled(causal_3d.AutoEncoderCausal3D.from_config({}, disable_weight_init), 0.05)


def test_the_latents_are_scaled_as_the_core_scales_them_and_decode_undoes_it(adapter, small_autoencoder, tmp_path):
    assert match_model_spec(TINY).latent_format["format"] == "wan21"
    vae = adapter.load_vae(write(tmp_path / "vae.safetensors", small_autoencoder.state_dict()))
    pixels = torch.rand(1, 3, 32, 48, generator=torch.Generator().manual_seed(0)) * 2 - 1
    mean, std = (torch.tensor(values).view(1, -1, 1, 1) for values in (causal_3d.LATENTS_MEAN, causal_3d.LATENTS_STD))
    with torch.no_grad():
        raw = vae.module.encode_image(pixels)
        shown = vae.module.decode_image(raw).clamp(-1, 1)

    latents = adapter.encode_images(vae, pixels)

    assert latents.shape == (1, CHANNELS, 4, 6)
    torch.testing.assert_close(latents, (raw - mean) / std)
    torch.testing.assert_close(adapter.decode(vae, latents), shown, **TOLERANCE)


def text_encoder_file(path, hidden):
    module = filled(Qwen3Model.from_config(
        {"hidden_size": hidden, "intermediate_size": 32, "num_layers": 2, "num_hidden_layers": 2, "vocab_size": SMALL_VOCABULARY}, disable_weight_init,
    ), 0.02)
    return write(path, {key: value.to(torch.bfloat16) for key, value in module.state_dict().items()})


def test_the_text_encoder_gives_the_two_parts_of_a_caption_and_reads_brackets_as_text(adapter, tmp_path, monkeypatch):
    monkeypatch.setattr(tokenization, "AnimaQwen3Tokenizer", with_small_vocabulary(tokenization.AnimaQwen3Tokenizer))
    encoder = adapter.load_text_encoder(text_encoder_file(tmp_path / "te.safetensors", TEXT))
    plain = tokenization.AnimaT5Tokenizer()._tok("saber (fate), 1girl")["input_ids"]

    captions = adapter.encode_captions(encoder, ["saber (fate), 1girl", ""])

    tagged, empty = captions.rows()
    assert encoder.role == "qwen3_06b"
    assert captions.context.shape[2] == adapter.footprint.text_width
    assert tagged["tokens"].tolist() == plain
    assert empty["context"].shape[0] == adapter.footprint.template_tokens == 1
    assert empty["tokens"].tolist() == [1]


def test_the_wider_text_encoder_of_the_same_kind_is_refused(adapter, tmp_path):
    with pytest.raises(importlib.import_module("engine.errors").EngineError) as caught:
        adapter.load_text_encoder(text_encoder_file(tmp_path / "te.safetensors", 2560))
    assert "is not the Anima text encoder" in caught.value.message


def test_the_load_test_fills_the_anima_preset_the_core_ships(adapter, tmp_path):
    recipe = adapter.load_test
    preset = {preset.id: preset for preset in load_all_presets(include_plugins=False)[0]}[recipe.preset_id]
    form = recipe.form_data(**MODELS, lora="lora-id")

    bound = bind_form(preset, recipe.mode, form_name=None, raw_form_data=form, user_id=None, storage_dir=str(tmp_path))

    assert preset.name == recipe.preset_name
    assert [bound.values[name] for name in ("steps", "cfg", "resolution")] == [4, 4.5, "512x512"]
    assert bound.values["loras"] == [{"model": make_model_ref("lora-id"), "strength": 1.0}]
    assert not [name for name in form if name in bound.stripped or name in bound.admin_pinned]


def test_a_whole_run_trains_draws_samples_and_reuses_its_caches(make_run, small_autoencoder, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(importlib.import_module("engine.families.anima_io"), "load_text_encoder", lambda path: LightEncoder(TEXT, tokens="t5xxl_ids"))
    changes = {
        "family": "anima", "samples.every_steps": 4, "samples.cfg": 4.5, "checkpoints.every_steps": 4, "training.preservation": 1.0,
        "samples.at_start": False, "training.grad_accumulation": 1,
        "weights.denoiser.path": str(write(tmp_path / "dit.safetensors", denoiser_state(False))),
        "weights.vae.path": str(write(tmp_path / "vae.safetensors", small_autoencoder.state_dict())),
    }
    run_dir = make_run(**{key.replace(".", "__"): value for key, value in changes.items()})

    run(run_dir)

    found = events(run_dir)
    texts = cache_files(run_dir, "text")
    assert finished(run_dir)["status"] == "done", finished(run_dir)
    assert checkpoint_steps(run_dir) == [4]
    assert of_type(found, "sample")
    assert all(torch.isfinite(torch.tensor(event["loss"])) for event in of_type(found, "progress"))
    assert texts and all({name: tensor.dtype for name, tensor in load_file(path).items()}["tokens"] == torch.int64 for path in texts)
    weights = lora_weights(run_dir, 4)
    ups = [tensor for key, tensor in weights.items() if key.endswith("lora_up.weight")]
    assert len(ups) == TARGETS and all(tensor.abs().sum() > 0 for tensor in ups)
