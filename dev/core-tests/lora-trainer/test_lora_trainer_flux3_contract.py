import importlib

import pytest
import torch
from safetensors.torch import save_file

from scripts.preset_render import load_all_presets
from src.features.forms.binding import bind_form
from src.features.models.form_refs import make_model_ref
from src.platform.runtime.native.arch.flux3.model import Flux3
from src.platform.runtime.native.detect.registry import match_model_spec
from src.platform.runtime.native.kernels import disable_weight_init, pick_operations
from src.platform.runtime.native.lora.apply import apply_loras
from src.platform.runtime.native.lora.key_mapping import map_lora_keys
from src.platform.runtime.native.sampling.flow_schedule import build_sigmas
from src.platform.runtime.native.text_encoders import loader, qwen3, tokenization
from src.platform.runtime.native.text_encoders.qwen3 import Qwen3Model
from test_lora_trainer_support import engine  # noqa: F401
from tests.platform.runtime.native._quant_layouts import convrot_descriptor, descriptor_blob, reference_quantize_convrot

HIDDEN, MLP, DEPTH, SINGLES, CHANNELS, TEXT = 64, 96, 2, 2, 16, 48
BLOCKS = 2 * DEPTH + SINGLES
RANK = 4
GROUP_SIZE = 16
PROJECTIONS = ("qkv", "mlp_in", "attn_out", "mlp_out")
SIGMA = torch.tensor([0.6])
TOLERANCE = {"rtol": 1e-4, "atol": 1e-5}
MODELS = {"denoiser": "denoiser-id", "text_encoder": "encoder-id", "vae": "vae-id"}


def config(fused=True):
    return {
        "image_model": "flux3", "hidden_size": HIDDEN, "num_heads": 2, "head_dim": 32, "depth": DEPTH, "depth_single_blocks": SINGLES,
        "in_channels": CHANNELS, "context_in_dim": TEXT, "mlp_hidden": MLP, "flow_map": False, "has_image_cond": True, "fused_qkv": fused,
    }


def filled(module, scale, seed=0):
    generator = torch.Generator().manual_seed(seed)
    with torch.no_grad():
        for name, parameter in module.named_parameters():
            if "norm" in name:
                parameter.copy_(torch.rand(parameter.shape, generator=generator) + 0.5)
            else:
                parameter.copy_(torch.randn(parameter.shape, generator=generator) * scale)
    return module.eval().requires_grad_(False)


def tiny_flux3():
    return filled(Flux3.from_config(config(), pick_operations(torch.float32, torch.float32)), 0.1)


def split_flux3():
    state = {}
    for key, value in tiny_flux3().state_dict().items():
        if key.endswith(".qkv.weight"):
            for name, part in zip(("q_proj", "k_proj", "v_proj"), value.chunk(3), strict=True):
                state[key.replace("qkv", name)] = part
        else:
            state[key] = value
    model = Flux3.from_config(config(fused=False), pick_operations(torch.float32, torch.float32))
    model.load_state_dict(state)
    return model.eval().requires_grad_(False)


def tiny_inputs(batch=1, length=5):
    generator = torch.Generator().manual_seed(0)
    return torch.randn(batch, CHANNELS, 4, 4, generator=generator), torch.randn(batch, length, TEXT, generator=generator)


@pytest.fixture
def adapter(engine):
    return importlib.import_module("engine.families").get("flux3_klein")


def conditioning(context, lengths=None):
    lengths = lengths or [context.shape[1]] * context.shape[0]
    mask = torch.arange(context.shape[1])[None] < torch.tensor(lengths)[:, None]
    return importlib.import_module("engine.families").Conditioning(context, mask)


def inject_everywhere(adapter, model, std=0.2, kind="lora"):
    injection = importlib.import_module("engine.lora").inject(adapter.lora_targets(model), RANK, 2.0, kind=kind, factor=4)
    generator = torch.Generator().manual_seed(0)
    with torch.no_grad():
        for parameter in injection.parameters():
            parameter.copy_(torch.randn(parameter.shape, generator=generator) * std)
    return injection


def write(path, tensors):
    save_file({key: value.contiguous() for key, value in tensors.items()}, str(path))
    return path


def denoiser_state(quantised):
    state = {key: value.to(torch.bfloat16) for key, value in tiny_flux3().state_dict().items()}
    if quantised:
        for key in [key for key in state if "blocks." in key and key.split(".")[-2] in PROJECTIONS]:
            name = key.removesuffix(".weight")
            codes, scale = reference_quantize_convrot(state.pop(key).float(), GROUP_SIZE)
            state |= {key: codes, f"{name}.weight_scale": scale, f"{name}.comfy_quant": descriptor_blob(convrot_descriptor(GROUP_SIZE))}
    return state


def test_the_blocks_are_those_text_to_image_runs_through_and_the_reference_blocks_are_left_alone(adapter):
    model = tiny_flux3()

    assert list(adapter.blocks(model)) == [*model.content_mode_blocks["image"], *model.txt_mode_blocks, *model.single_blocks]
    assert len(adapter.lora_targets(model)) == 4 * BLOCKS


@pytest.mark.parametrize("kind, trained_on, used_on", [
    ("lora", tiny_flux3, tiny_flux3), ("lora", tiny_flux3, split_flux3), ("lora", split_flux3, tiny_flux3),
    ("lokr", tiny_flux3, tiny_flux3), ("lokr", tiny_flux3, split_flux3), ("lokr", split_flux3, split_flux3),
])
def test_a_lora_reproduces_the_trained_model_on_files_with_fused_and_with_separate_attention(adapter, kind, trained_on, used_on):
    model = trained_on()
    injection = inject_everywhere(adapter, model, kind=kind)
    x, context = tiny_inputs()
    with torch.no_grad():
        trained = adapter.forward(model, x, SIGMA, conditioning(context))
        base = used_on()(x, SIGMA, context)
    state = injection.state_dict()

    _, unmatched = map_lora_keys(state, used_on())
    merged = used_on()
    _, missed = apply_loras(merged, [(state, 1.0)])
    with torch.no_grad():
        reproduced = merged(x, SIGMA, context)

    assert unmatched == [] and missed == []
    assert (trained - base).abs().max() > 1e-2
    torch.testing.assert_close(reproduced, trained, **TOLERANCE)


def test_checkpointed_blocks_give_the_same_gradients_and_every_lora_pair_has_one(adapter):
    memory = importlib.import_module("engine.memory")

    def gradients(checkpointed):
        model = tiny_flux3()
        injection = inject_everywhere(adapter, model, std=0.05)
        restore = memory.enable_checkpointing(adapter.blocks(model)) if checkpointed else None
        blocks = (*model.content_mode_blocks["image"], *model.txt_mode_blocks, *model.single_blocks)
        assert all(isinstance(block, memory.CheckpointedBlock) == checkpointed for block in blocks)
        latents, context = tiny_inputs()
        noise = torch.randn(latents.shape, generator=torch.Generator().manual_seed(1))
        output = adapter.forward(model, adapter.noisy_input(latents, noise, SIGMA), SIGMA, conditioning(context))
        torch.nn.functional.mse_loss(output, adapter.target(latents, noise)).backward()
        if restore:
            restore()
        return [parameter.grad.clone() for parameter in injection.parameters()]

    plain, checked = gradients(False), gradients(True)
    assert all(gradient.abs().sum() > 0 for gradient in plain)
    for left, right in zip(plain, checked, strict=True):
        torch.testing.assert_close(left, right)


def test_a_batch_of_captions_of_different_lengths_gives_what_each_gives_alone(adapter):
    model = tiny_flux3()
    x, context = tiny_inputs(batch=2, length=9)
    sigma = torch.tensor([0.3, 0.8])
    with torch.no_grad():
        together = adapter.forward(model, x, sigma, conditioning(context, [5, 9]))
        alone = [model(x[:1], sigma[:1], context[:1, :5]), model(x[1:], sigma[1:], context[1:])]

    torch.testing.assert_close(together, torch.cat(alone), **TOLERANCE)


def test_a_guided_sample_follows_the_schedule_of_the_core_step_by_step(adapter):
    model = tiny_flux3()
    _, context = tiny_inputs()
    shift = adapter.sample_profiles["faithful"]["shift"]
    seen = []
    model.register_forward_pre_hook(lambda module, args: seen.append(float(args[1][0])))

    sample = adapter.sample(model, conditioning(context), conditioning(context[:, :3]), (1, CHANNELS, 4, 4), 4, 3.5, shift, 7)

    settings = match_model_spec(config()).sampling_settings
    assert settings["shift"] == shift and settings["guidance"] == "cfg"
    assert seen[::2] == seen[1::2] == pytest.approx(build_sigmas(4, shift=settings["shift"])[:-1].tolist())
    assert torch.isfinite(sample).all()


@pytest.mark.parametrize("quantised", [False, True])
def test_a_denoiser_file_is_loaded_by_the_core_frozen_and_its_loras_receive_gradients(adapter, tmp_path, quantised):
    path = write(tmp_path / "flux3.safetensors", denoiser_state(quantised))
    layout = adapter.layout(path)

    model = adapter.load_denoiser(path)
    stored = model.single_blocks[0].qkv.weight.dtype
    injection = inject_everywhere(adapter, model, std=0.05)
    x, context = tiny_inputs()
    output = adapter.forward(model, x.to(model.compute_dtype), SIGMA, conditioning(context.to(model.compute_dtype)))
    output.float().square().mean().backward()

    assert layout.format == ("int8_convrot" if quantised else "bf16")
    assert stored == (torch.int8 if quantised else torch.bfloat16)
    assert [target.stems for target in layout.targets] == [target.stems for target in adapter.lora_targets(adapter.load_denoiser(path))]
    assert all(parameter.grad is not None and torch.isfinite(parameter.grad).all() for parameter in injection.parameters())


class EightTokens:
    def __call__(self, texts, device="cpu"):
        return torch.arange(1, 9, device=device)[None], torch.tensor([[1] * 5 + [0] * 3], device=device)


def text_encoder_file(path):
    module = filled(Qwen3Model.from_config(
        {"hidden_size": 2560, "intermediate_size": 8, "num_layers": 9, "num_hidden_layers": 9, "vocab_size": 30, "head_dim": 128},
        disable_weight_init,
    ), 0.02)
    state = {key: value.to(torch.bfloat16) for key, value in module.state_dict().items()}
    return write(path, {**state, "model.visual.patch_embed.proj.weight": torch.zeros(1, dtype=torch.bfloat16)})


def test_the_captions_keep_the_padding_the_generation_shows_to_the_model(adapter, tmp_path, monkeypatch):
    monkeypatch.setattr(loader, "Flux3Tokenizer", EightTokens)
    monkeypatch.setattr(qwen3, "FLUX3_LAYERS", tuple(range(len(qwen3.FLUX3_LAYERS))))

    encoder = adapter.load_text_encoder(text_encoder_file(tmp_path / "te.safetensors"))
    captions = adapter.encode_captions(encoder, ["a red cat"])

    assert encoder.role == "flux3_qwen3vl"
    assert captions.context.shape == (1, 8, adapter.footprint.text_width)
    assert captions.mask.all()


def test_the_disk_estimate_covers_the_padded_length_of_any_caption(adapter):
    tokenizer = tokenization.Flux3Tokenizer()
    for text in ("", "a red cat", "word " * 75, "é" * 90):
        assert tokenizer([text])[0].shape[1] <= adapter.footprint.template_tokens + len(text.encode("utf-8"))


def test_the_load_test_fills_the_flux3_preset_the_core_ships(adapter, tmp_path):
    recipe = adapter.load_test
    preset = {preset.id: preset for preset in load_all_presets(include_plugins=False)[0]}[recipe.preset_id]
    form = recipe.form_data(**MODELS, lora="lora-id")

    bound = bind_form(preset, recipe.mode, form_name=None, raw_form_data=form, user_id=None, storage_dir=str(tmp_path))

    assert preset.name == recipe.preset_name
    assert [bound.values[name] for name in ("speed_profile", "steps", "cfg", "resolution")] == ["custom", 4, 3.5, "512x512"]
    assert bound.values["loras"] == [{"model": make_model_ref("lora-id"), "strength": 1.0}]
    assert not [name for name in form if name in bound.stripped or name in bound.admin_pinned]
