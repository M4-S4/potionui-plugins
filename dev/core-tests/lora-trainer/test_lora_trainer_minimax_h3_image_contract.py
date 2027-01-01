import importlib
import json
from types import SimpleNamespace

import pytest
import torch
from safetensors.torch import load_file, save_file

from scripts.preset_render import load_all_presets
from src.features.forms.binding import bind_form
from src.features.models.form_refs import make_model_ref
from src.platform.runtime.native.arch.minimax_h3.config import MiniMaxH3Config
from src.platform.runtime.native.arch.minimax_h3.image import MiniMaxH3ImageModel
from src.platform.runtime.native.kernels import disable_weight_init, pick_operations
from src.platform.runtime.native.lora.apply import apply_loras
from src.platform.runtime.native.lora.key_mapping import map_lora_keys
from src.platform.runtime.native.sampling.algorithms.euler import sample_euler
from src.platform.runtime.native.sampling.cfg import FlowMapGuidance
from src.platform.runtime.native.sampling.flow_schedule import h3_image_pdd_sigmas
from src.platform.runtime.native.text_encoders import loader, qwen3, tokenization
from src.platform.runtime.native.vae.minimax_h3_image import MiniMaxH3ImageVAE, pixels_to_vae_input, vae_output_to_unit
from test_lora_trainer_moss_io import caption_encoder, vae_file  # noqa: F401
from test_lora_trainer_support import SMALL_VOCABULARY, engine  # noqa: F401
from test_lora_trainer_tiny_run import cache_files, checkpoint_steps, denoiser_128, events, finished, lora_weights, make_run, of_type, run  # noqa: F401
from tests.platform.runtime.native._quant_layouts import convrot_descriptor, descriptor_blob, reference_quantize_convrot

FAMILY = "minimax_h3_image"
LEVELS = h3_image_pdd_sigmas(6)
HIDDEN, TEXT, CHANNELS, DEPTH = 64, 5120, 24, 2
TINY = {
    "image_model": FAMILY, "hidden_size": HIDDEN, "num_layers": DEPTH, "num_refiner_layers": 1, "num_attention_heads": 2,
    "attention_head_dim": 48, "ffn_dim": 48, "in_channels": CHANNELS, "audio_in_channels": None, "patch_size": (1, 2, 2), "text_dim": TEXT,
    "rope_freq_dim": 3, "pruned": True, "time_embed_dim": 6, "adaln_curve_grid": 5, "pdd_steps": 6, "pdd_sigmas": tuple(LEVELS.tolist()),
}
METADATA = {"config": json.dumps({"transformer": {"pdd_steps": 6, "pdd_sigmas": LEVELS.tolist()}})}
PROJECTIONS = ("attn.qkv_proj", "attn.out_proj", "mlp.fc1", "mlp.fc2")
TARGETS = DEPTH * len(PROJECTIONS)
RANK = 4
GROUP_SIZE = 16
SIGMA = LEVELS[3:4]
TOLERANCE = {"rtol": 1e-4, "atol": 1e-5}
MODELS = {"denoiser": "denoiser-id", "text_encoder": "encoder-id", "vae": "vae-id"}


def filled(module, scale, seed=0):
    generator = torch.Generator().manual_seed(seed)
    with torch.no_grad():
        for name, tensor in module.state_dict().items():
            if "norm" in name:
                tensor.copy_(torch.rand(tensor.shape, generator=generator) + 0.5)
            elif "latents_" not in name and "inv_freq" not in name:
                tensor.copy_(torch.randn(tensor.shape, generator=generator) * scale)
    return module.eval().requires_grad_(False)


def tiny_h3(seed=0):
    model = filled(MiniMaxH3ImageModel(MiniMaxH3Config.from_detect_config(TINY), pick_operations(torch.float32, torch.float32), dtype=torch.float32), 0.05, seed)
    model.rope.inv_freq = 1.0 / (10000.0 ** (torch.arange(3, dtype=torch.float32) / 3))
    model.post_load()
    return model


def caption(length=5, seed=0):
    return {"context": torch.randn(length, TEXT, generator=torch.Generator().manual_seed(seed)) * 0.1}


def latents_of(batch=1, seed=0):
    return torch.randn(batch, CHANNELS, 4, 6, generator=torch.Generator().manual_seed(seed))


def conditioning(*rows):
    return importlib.import_module("engine.families").pack(rows or (caption(),))


def as_the_core_calls_it(model, x, step, row):
    return model(x[:, :, None], LEVELS[step:step + 1], row["context"][None], flow_map_target=LEVELS[step + 1:step + 2])[:, :, 0]


@pytest.fixture
def adapter(engine):  # noqa: F811
    return importlib.import_module("engine.families").get(FAMILY)


def inject_everywhere(adapter, model, seed=0, std=0.1, kind="lora"):
    injection = importlib.import_module("engine.lora").inject(adapter.lora_targets(model), RANK, 2.0, kind=kind, factor=4)
    generator = torch.Generator().manual_seed(seed)
    with torch.no_grad():
        for parameter in injection.parameters():
            parameter.copy_(torch.randn(parameter.shape, generator=generator) * std)
    return injection


def training_state(std=0.05):
    generator = torch.Generator().manual_seed(9)
    paths = [f"blocks.{index}.{name}" for index in range(DEPTH) for name in PROJECTIONS] + [f"token_refiner.blocks.0.{name}" for name in PROJECTIONS]
    model = tiny_h3()
    state = {}
    for path in paths:
        linear = model.get_submodule(path)
        for part, shape in (("A", (RANK, linear.in_features)), ("B", (linear.out_features, RANK))):
            state[f"diffusion_model.{path}.lora_{part}.weight"] = (torch.randn(shape, generator=generator) * std).to(torch.bfloat16)
    return state


def attached(model, strength=1.0):
    return importlib.import_module("engine.training_lora").attach(model, training_state(), strength)


def write(path, tensors, metadata=None):
    save_file({key: value.contiguous() for key, value in tensors.items()}, str(path), metadata)
    return path


def denoiser_file(path, quantised):
    state = tiny_h3().state_dict()
    state = {key: value if value.dtype == torch.float32 and key.startswith(("video_patch_proj", "final_layer.video_out", "adaln_t", "rope")) else value.to(torch.bfloat16)
             for key, value in state.items()}
    if quantised:
        for stem in [f"blocks.{index}.{name}" for index in range(DEPTH) for name in PROJECTIONS]:
            codes, scale = reference_quantize_convrot(state.pop(f"{stem}.weight").float(), GROUP_SIZE)
            state |= {f"{stem}.weight": codes, f"{stem}.weight_scale": scale, f"{stem}.comfy_quant": descriptor_blob(convrot_descriptor(GROUP_SIZE))}
    return write(path, state, METADATA)


def test_captions_and_noise_levels_of_a_batch_give_what_the_core_gives_each_of_them_alone(adapter):
    model = tiny_h3()
    rows = caption(3), caption(9, seed=1)
    x = latents_of(2)
    with torch.no_grad():
        together = adapter.forward(model, x, LEVELS[[1, 4]].to(torch.bfloat16), conditioning(*rows))
        alone = [as_the_core_calls_it(model, x[index:index + 1], step, row) for index, (step, row) in enumerate(zip((1, 4), rows))]

    torch.testing.assert_close(together, torch.cat(alone), **TOLERANCE)


def test_each_noise_level_goes_through_an_output_head_of_its_own(adapter):
    model = tiny_h3()
    changed = tiny_h3()
    rows = changed.final_layer.video_out.weight.shape[0] // 6
    with torch.no_grad():
        changed.final_layer.video_out.weight[2 * rows:3 * rows] += 1.0
        differs = [
            not torch.allclose(*(adapter.forward(each, latents_of(), LEVELS[step:step + 1], conditioning()) for each in (model, changed)))
            for step in range(6)
        ]

    assert differs == [False, False, True, False, False, False]


def test_a_sample_is_the_one_the_core_sampler_draws_with_the_same_noise(adapter):
    model = tiny_h3()
    row = caption()
    shape = adapter.latent_shape(model, 1, 64, 96)
    noise = torch.randn(shape, generator=torch.Generator().manual_seed(7))[:, :, None]

    def model_fn(x, sigma, cond):
        return model(x, sigma, row["context"][None], **cond)

    with torch.no_grad():
        expected = sample_euler(model_fn, noise, LEVELS, FlowMapGuidance(LEVELS), {})
    drawn = adapter.sample(model, conditioning(row), None, shape, 6, 1.0, 1.0, 7)

    assert shape == (1, CHANNELS, 4, 6)
    torch.testing.assert_close(drawn, expected[:, :, 0], **TOLERANCE)


@pytest.mark.parametrize(("kind", "std"), [("lora", 0.1), ("lokr", 0.4)])
def test_the_core_loader_maps_every_exported_key_and_reproduces_the_trained_model(adapter, kind, std):
    model = tiny_h3()
    injection = inject_everywhere(adapter, model, std=std, kind=kind)
    x, row = latents_of(), caption()
    with torch.no_grad():
        trained = adapter.forward(model, x, SIGMA, conditioning(row))
        base = as_the_core_calls_it(tiny_h3(), x, 3, row)
    state = injection.state_dict()

    mapped, unmatched = map_lora_keys(state, tiny_h3())
    merged = tiny_h3()
    patched, missed = apply_loras(merged, [(state, 1.0)])
    with torch.no_grad():
        reproduced = as_the_core_calls_it(merged, x, 3, row)

    assert unmatched == [] and missed == []
    assert len(mapped) == TARGETS and patched == TARGETS
    assert (trained - base).abs().max() > 1e-2
    torch.testing.assert_close(reproduced, trained, **TOLERANCE)


def test_the_training_lora_changes_the_model_as_the_core_would_apply_it_and_leaves_it_when_switched_off(adapter):
    model, merged = tiny_h3(), tiny_h3()
    inject_everywhere(adapter, model, std=0.0)
    frozen = attached(model, 0.5)
    patched, missed = apply_loras(merged, [(training_state(), 0.5)])
    x, cond, row = latents_of(), conditioning(), caption()
    with torch.no_grad():
        on = adapter.forward(model, x, SIGMA, cond)
        with frozen.disabled():
            off = adapter.forward(model, x, SIGMA, cond)
        again = adapter.forward(model, x, SIGMA, cond)
        applied, plain = as_the_core_calls_it(merged, x, 3, row), as_the_core_calls_it(tiny_h3(), x, 3, row)

    assert patched == TARGETS + len(PROJECTIONS) and missed == []
    assert (on - off).abs().max() > 1e-3
    torch.testing.assert_close(on, applied, **TOLERANCE)
    torch.testing.assert_close(off, plain, **TOLERANCE)
    torch.testing.assert_close(again, on)


def test_an_image_of_2048_pixels_trains_and_draws_as_the_core_does_and_gives_every_lora_a_gradient(adapter):
    memory = importlib.import_module("engine.memory")
    model = tiny_h3()
    injection = inject_everywhere(adapter, model, std=0.05)
    frozen = attached(model)
    blocks = adapter.blocks(model)
    memory.offload_blocks(blocks, DEPTH, torch.device("cpu"), stage=lambda home: home.clone())
    memory.enable_checkpointing(blocks)
    shape = adapter.latent_shape(model, 1, 2048, 2048)
    x, row = torch.randn(shape, generator=torch.Generator().manual_seed(0)), caption()
    merged = tiny_h3()
    apply_loras(merged, [(injection.state_dict(), 1.0)])

    adapter.forward(model, x, SIGMA, conditioning(row)).square().mean().backward()
    with torch.no_grad(), frozen.disabled():
        drawn = adapter.forward(model, x, SIGMA, conditioning(row))
        expected = as_the_core_calls_it(merged, x, 3, row)

    assert shape == (1, CHANNELS, 128, 128)
    assert all(parameter.grad is not None and parameter.grad.abs().sum() > 0 for parameter in injection.parameters())
    torch.testing.assert_close(drawn, expected, **TOLERANCE)


def test_blocks_checkpointed_and_kept_in_ram_give_the_same_gradients_and_only_the_trained_loras_have_one(adapter):
    memory = importlib.import_module("engine.memory")

    def gradients(sparing):
        model = tiny_h3()
        injection = inject_everywhere(adapter, model, std=0.05)
        attached(model)
        blocks = adapter.blocks(model)
        if sparing:
            memory.offload_blocks(blocks, DEPTH, torch.device("cpu"), stage=lambda home: home.clone())
            memory.enable_checkpointing(blocks)
        latents = latents_of()
        noise = torch.randn(latents.shape, generator=torch.Generator().manual_seed(1))
        output = adapter.forward(model, adapter.noisy_input(latents, noise, SIGMA), SIGMA, conditioning())
        torch.nn.functional.mse_loss(output, adapter.target(latents, noise)).backward()
        trained = {id(parameter) for parameter in injection.parameters()}
        assert all(parameter.grad is None for parameter in model.parameters() if id(parameter) not in trained)
        return [parameter.grad.clone() for parameter in injection.parameters()]

    plain, spared = gradients(False), gradients(True)
    assert len(plain) == 2 * TARGETS and all(gradient.abs().sum() > 0 for gradient in plain)
    for left, right in zip(plain, spared, strict=True):
        torch.testing.assert_close(left, right)


@pytest.mark.parametrize("quantised", [False, True])
def test_a_denoiser_file_is_loaded_by_the_core_frozen_and_its_loras_receive_gradients(adapter, tmp_path, quantised):
    path = denoiser_file(tmp_path / "h3.safetensors", quantised)
    layout = adapter.layout(path)

    model = adapter.load_denoiser(path)
    injection = inject_everywhere(adapter, model, std=0.05)
    attached(model)
    output = adapter.forward(model, latents_of().to(model.compute_dtype), SIGMA, conditioning().to("cpu", model.compute_dtype))
    output.float().square().mean().backward()

    assert layout.format == ("int8_convrot" if quantised else "bf16")
    assert {target.stems for target in layout.targets} == {(key.rsplit(".", 2)[0],) for key in injection.state_dict() if key.endswith("lora_down.weight")}
    assert all(parameter.grad is not None and torch.isfinite(parameter.grad).all() for parameter in injection.parameters())


@pytest.fixture(scope="module")
def small_autoencoder():
    vae = MiniMaxH3ImageVAE(decoder_num_layers=1, decoder_num_attention_heads=1, decoder_attention_head_dim=64, operations=disable_weight_init)
    vae.post_load()
    return filled(vae, 0.05)


def test_the_latents_are_scaled_as_the_core_scales_them_and_decode_gives_the_picture_the_core_gives(adapter, small_autoencoder):
    vae = SimpleNamespace(module=small_autoencoder, compute_dtype=torch.float32)
    pixels = torch.rand(1, 3, 32, 48, generator=torch.Generator().manual_seed(0)) * 2 - 1
    with torch.no_grad():
        latent = small_autoencoder.normalize(small_autoencoder.encode(pixels_to_vae_input(pixels[:, :, None])))
        shown = vae_output_to_unit(small_autoencoder.decode(small_autoencoder.denormalize(latent)))[:, :, 0] * 2 - 1

    latents = adapter.encode_images(vae, pixels)

    assert latents.shape == (1, CHANNELS, 2, 3)
    torch.testing.assert_close(latents, latent[:, :, 0])
    torch.testing.assert_close(adapter.decode(vae, latents), shown, **TOLERANCE)


def test_an_autoencoder_file_without_its_encoder_is_refused(adapter, small_autoencoder, tmp_path):
    state = {key: value for key, value in small_autoencoder.state_dict().items() if not key.startswith(("encoder.", "quant_conv."))}
    with pytest.raises(importlib.import_module("engine.errors").EngineError) as caught:
        adapter.load_vae(write(tmp_path / "vae.safetensors", state))
    assert "holds the decoder only" in caught.value.message


@pytest.fixture
def small_text_encoder(monkeypatch, tmp_path):
    class Folded(tokenization.MiniMaxH3Tokenizer):
        def __call__(self, text):
            return [token % SMALL_VOCABULARY for token in super().__call__(text)]

    monkeypatch.setattr(qwen3, "MINIMAX_H3_TEXT_ENCODER_LAYER_INDEX", 1)
    monkeypatch.setattr(qwen3, "MINIMAX_H3_EMPTY_PRESENTATION_TOKEN_ID", 0)
    monkeypatch.setattr(loader, "MiniMaxH3Tokenizer", Folded)
    module = filled(qwen3.Qwen3Model.from_config(
        {"hidden_size": TEXT, "intermediate_size": 32, "num_layers": 2, "num_hidden_layers": 2, "vocab_size": SMALL_VOCABULARY}, disable_weight_init,
    ), 0.02)
    tower = {"visual.patch_embed.proj.bias": torch.zeros(4, dtype=torch.bfloat16)}
    return write(tmp_path / "te.safetensors", {key: value.to(torch.bfloat16) for key, value in module.state_dict().items()} | tower)


def test_the_text_encoder_gives_each_caption_its_tokens_and_the_same_states_with_its_blocks_kept_in_ram(adapter, small_text_encoder):
    memory = importlib.import_module("engine.memory")
    encoder = adapter.load_text_encoder(small_text_encoder)
    words = len(tokenization.MiniMaxH3Tokenizer()("a red cat"))

    captions = adapter.encode_captions(encoder, ["a red cat", ""])
    blocks = adapter.text_blocks(encoder)
    memory.offload_blocks(blocks, len(blocks), torch.device("cpu"), stage=lambda home: home.clone())
    spared = adapter.encode_captions(encoder, ["a red cat", ""])

    assert encoder.role == "qwen3vl_32b"
    assert len(blocks) == 2
    assert captions.context.shape[2] == adapter.footprint.text_width
    assert captions.mask.sum(dim=1).tolist() == [adapter.footprint.template_tokens + words, 1]
    torch.testing.assert_close(spared.context, captions.context)


def test_the_load_test_fills_the_h3_image_preset_the_core_ships(adapter, tmp_path):
    recipe = adapter.load_test
    preset = {preset.id: preset for preset in load_all_presets(include_plugins=False)[0]}[recipe.preset_id]
    form = recipe.form_data(**MODELS, lora="lora-id")

    bound = bind_form(preset, recipe.mode, form_name=None, raw_form_data=form, user_id=None, storage_dir=str(tmp_path))

    assert preset.name == recipe.preset_name
    assert bound.values["resolution"] == "2048x2048"
    (picked,) = bound.values["loras"]
    assert (picked["model"], picked["strength"]) == (make_model_ref("lora-id"), 1.0)
    assert not [name for name in form if name in bound.stripped or name in bound.admin_pinned]


def test_a_whole_run_trains_with_the_training_lora_and_draws_its_samples_without_it(make_run, small_autoencoder, small_text_encoder, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(
        importlib.import_module("engine.families.minimax_h3_image_io"), "load_vae",
        lambda path: SimpleNamespace(module=small_autoencoder, compute_dtype=torch.float32),
    )
    frozen = importlib.import_module("engine.training_lora")
    adapter_class = type(importlib.import_module("engine.families").get(FAMILY))
    enabled = {"train": set(), "sample": set()}
    forward, sample = adapter_class.forward, adapter_class.sample
    drawing = []

    def seen(module):
        return {wrapper.enabled for wrapper in module.modules() if isinstance(wrapper, frozen.FrozenLora)}

    def watched_forward(self, module, *arguments):
        enabled["sample" if drawing else "train"] |= seen(module)
        return forward(self, module, *arguments)

    def watched_sample(self, *arguments):
        drawing.append(True)
        try:
            return sample(self, *arguments)
        finally:
            drawing.clear()

    monkeypatch.setattr(adapter_class, "forward", watched_forward)
    monkeypatch.setattr(adapter_class, "sample", watched_sample)
    changes = {
        "family": FAMILY, "samples.every_steps": 4, "samples.steps": 6, "samples.cfg": 1.0, "checkpoints.every_steps": 4, "training.preservation": 1.0,
        "memory_preset.offloaded_blocks": 1, "buckets.step": 32, "buckets.area": 64 * 64,
        "weights.denoiser.path": str(denoiser_file(tmp_path / "dit.safetensors", False)),
        "weights.text_encoder.path": str(small_text_encoder),
        "training.training_lora": {
            "model_id": "adapter", "sha256": "a" * 64, "strength": 1.0, "path": str(write(tmp_path / "adapter.safetensors", training_state())),
        },
    }
    run_dir = make_run(**{key.replace(".", "__"): value for key, value in changes.items()})

    run(run_dir)

    found = events(run_dir)
    texts = cache_files(run_dir, "text")
    assert finished(run_dir)["status"] == "done", finished(run_dir)
    assert checkpoint_steps(run_dir) == [4]
    assert of_type(found, "sample")
    assert enabled == {"train": {True}, "sample": {False}}
    assert all(torch.isfinite(torch.tensor(event["loss"])) for event in of_type(found, "progress"))
    assert texts and all(set(load_file(path)) == {"context"} for path in texts)
    weights = lora_weights(run_dir, 4)
    ups = [tensor for key, tensor in weights.items() if key.endswith("lora_up.weight")]
    assert len(ups) == TARGETS and len(weights) == 3 * TARGETS
    assert sum(bool(tensor.abs().sum() > 0) for tensor in ups) == TARGETS
