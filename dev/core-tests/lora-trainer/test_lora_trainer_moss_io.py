import importlib
import json
import os
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest
import torch
from safetensors.torch import save_file

from src.pipelines.pipes.model_loader.moss_image.moss_image_clip import MossImageClipTextEncoder
from src.platform.runtime.model_headers.signatures import family_from_keys
from src.platform.runtime.native.engine import NativeGenerator
from src.platform.runtime.native.kernels import disable_weight_init
from src.platform.runtime.native.text_encoders import loader as text_encoder_loader
from src.platform.runtime.native.text_encoders.qwen35 import MossImageTextEncoder, Qwen35Config, Qwen35Model
from src.platform.runtime.native.text_encoders.tokenization import MossImageTokenizer
from src.platform.runtime.native.vae.ae_2d import AutoEncoder2D
from src.plugin_api import native
from test_lora_trainer_moss_contract import adapter, inject_everywhere  # noqa: F401
from test_lora_trainer_moss_flow import SIGMA, conditioning
from test_lora_trainer_support import DEPTH, PUBLISHED_DEPTH, REPO_ROOT, TEXT_DIM, engine, published_size_moss, tiny_inputs, tiny_moss  # noqa: F401
from tests.platform.runtime.native._quant_layouts import convrot_descriptor, descriptor_blob, reference_quantize_convrot

MODULE = "engine.families.moss_image_io"
LISTINGS = REPO_ROOT / "tests" / "platform" / "runtime" / "native" / "arch" / "fixtures"
GROUP_SIZE = 16
PROJECTIONS = ("qkv", "o", "ffn_up_gate", "ffn_down")
DTYPE_BYTES = {"BF16": 2, "F16": 2, "F32": 4, "I8": 1, "U8": 1}
REAL_TEXT_DIM = 4096
SMALL_TEXT_ENCODER = {
    "num_layers": 4, "intermediate_size": 64, "num_attention_heads": 2, "num_key_value_heads": 1, "head_dim": 32,
    "linear_conv_kernel_dim": 4, "partial_rotary_factor": 0.25, "rope_theta": 10000000.0,
    "layer_types": ["linear_attention", "linear_attention", "linear_attention", "full_attention"],
}
FLUX2_AUTOENCODER = {
    "vae_type": "flux2_ae", "latent_channels": 32, "in_channels": 3, "out_channels": 3,
    "key_layout": "diffusers", "has_quant_conv": True, "has_batchnorm": True,
}
MODEL_FILES = {
    "denoiser": "LORA_TRAINER_MOSS_DIT",
    "text_encoder": "LORA_TRAINER_MOSS_TEXT_ENCODER",
    "vae": "LORA_TRAINER_MOSS_VAE",
}


def io():
    return importlib.import_module(MODULE)


def write(path, tensors):
    save_file({key: value.contiguous() for key, value in tensors.items()}, str(path))
    return path


def bf16_state():
    return {key: value.to(torch.bfloat16) for key, value in tiny_moss().state_dict().items()}


def quantise(state, key):
    codes, scale = reference_quantize_convrot(state[f"{key}.weight"].float(), GROUP_SIZE)
    return {f"{key}.weight": codes, f"{key}.weight_scale": scale, f"{key}.comfy_quant": descriptor_blob(convrot_descriptor(GROUP_SIZE))}


def int8_state(state):
    out = dict(state)
    for layer in range(DEPTH):
        for name in PROJECTIONS:
            key = f"layers.{layer}.proj.{name}"
            del out[f"{key}.weight"]
            out.update(quantise(state, key))
    return out


def split_state(state, quantised):
    out = dict(state)
    for layer in range(DEPTH):
        fused = out.pop(f"layers.{layer}.proj.qkv.weight")
        for name, part in zip(("q", "k", "v"), fused.chunk(3)):
            key = f"layers.{layer}.proj.{name}"
            if quantised:
                out.update(quantise({f"{key}.weight": part}, key))
            else:
                out[f"{key}.weight"] = part
    return out


def without_block(state, index):
    return {key: value for key, value in state.items() if not key.startswith(f"layers.{index}.")}


def write_listing(path, listing):
    header = {}
    offset = 0
    for line in (LISTINGS / listing).read_text().splitlines():
        key, dtype, shape = line.split("\t")
        dims = [int(dim) for dim in shape.split(",")] if shape else []
        size = DTYPE_BYTES[dtype]
        for dim in dims:
            size *= dim
        header[key] = {"dtype": dtype, "shape": dims, "data_offsets": [offset, offset + size]}
        offset += size
    raw = json.dumps(header).encode("utf-8")
    with open(path, "wb") as handle:
        handle.write(struct.pack("<Q", len(raw)))
        handle.write(raw)
        handle.truncate(8 + len(raw) + offset)
    return path


def refusal(path):
    errors = importlib.import_module("engine.errors")
    with pytest.raises(errors.EngineError) as caught:
        io().accepts(path)
    assert caught.value.error_class == "weights"
    assert "MOSS-Image" in caught.value.message
    assert Path(path).name in caught.value.message
    return caught.value


def core_loads(path):
    return native.load_native_component(path, "diffusion_model")


def small_text_encoder(hidden, vocab, seed=0):
    module = Qwen35Model.from_config(
        {**SMALL_TEXT_ENCODER, "hidden_size": hidden, "vocab_size": vocab,
         "linear_num_key_heads": 1, "linear_num_value_heads": 2, "linear_key_head_dim": 128, "linear_value_head_dim": 16},
        disable_weight_init,
    )
    generator = torch.Generator().manual_seed(seed)
    with torch.no_grad():
        for parameter in module.parameters():
            parameter.copy_(torch.randn(parameter.shape, generator=generator) * 0.15)
    module.post_load()
    return module


def flux2_autoencoder_layout(seed=0):
    module = AutoEncoder2D.from_config(FLUX2_AUTOENCODER, disable_weight_init)
    generator = torch.Generator().manual_seed(seed)
    with torch.no_grad():
        for parameter in module.parameters():
            parameter.copy_(torch.randn(parameter.shape, generator=generator) * 0.02)
        module.bn.running_mean.copy_(torch.randn(module.bn.running_mean.shape, generator=generator) * 0.1)
        module.bn.running_var.copy_(torch.rand(module.bn.running_var.shape, generator=generator) + 0.5)
    state = {}
    for key, value in module.state_dict().items():
        if key.startswith("quant_conv."):
            key = f"encoder.{key}"
        elif key.startswith("post_quant_conv."):
            key = f"decoder.{key}"
        state[key] = value.to(torch.bfloat16) if value.is_floating_point() else value
    return state


def never_called(*args):
    raise AssertionError("the engine called a stand-in it should only have checked")


class WordTokenizer:
    def __call__(self, texts, device="cpu"):
        return torch.tensor([[1 + len(word) for word in f"start {texts[0]}".split()]], device=device)


@pytest.fixture(scope="module")
def denoiser_file(tmp_path_factory):
    return write(tmp_path_factory.mktemp("denoiser") / "dit.safetensors", bf16_state())


@pytest.fixture(scope="module")
def vae_file(tmp_path_factory):
    return write(tmp_path_factory.mktemp("vae") / "vae.safetensors", flux2_autoencoder_layout())


@pytest.fixture(scope="module")
def caption_encoder():
    return MossImageTextEncoder(small_text_encoder(TEXT_DIM, Qwen35Config().vocab_size), MossImageTokenizer())


@pytest.fixture
def core_returns(monkeypatch):
    def install(component):
        monkeypatch.setattr(native, "load_native_component", lambda path, kind: component)

    return install


def test_a_bf16_file_with_fused_qkv_is_accepted_and_the_core_loads_it(engine, tmp_path):
    path = write(tmp_path / "dit.safetensors", bf16_state())
    assert io().accepts(path) is None
    assert core_loads(path).module.layers[0].proj["qkv"].weight.dtype == torch.bfloat16


def test_an_int8_convrot_file_with_fused_qkv_is_accepted_and_the_core_loads_it(engine, tmp_path):
    path = write(tmp_path / "dit.safetensors", int8_state(bf16_state()))
    assert io().accepts(path) is None
    assert core_loads(path).module.layers[0].proj["qkv"].weight.dtype == torch.int8


def test_a_file_under_a_diffusion_model_prefix_is_accepted_as_the_core_strips_the_prefix(engine, tmp_path):
    path = write(tmp_path / "dit.safetensors", {f"model.diffusion_model.{key}": value for key, value in bf16_state().items()})
    assert io().accepts(path) is None
    assert core_loads(path).spec.family == "moss_image"


def test_a_bf16_file_with_separate_q_k_v_is_accepted_as_the_core_fuses_them(engine, tmp_path):
    path = write(tmp_path / "dit.safetensors", split_state(bf16_state(), quantised=False))
    assert io().accepts(path) is None
    assert core_loads(path).module.layers[0].proj["qkv"].weight.shape[0] == 3 * tiny_moss().cfg.dim


def test_a_file_with_separate_quantised_q_k_v_is_refused_as_the_core_refuses_it(engine, tmp_path):
    path = write(tmp_path / "dit.safetensors", split_state(int8_state(bf16_state()), quantised=True))
    assert "separate" in refusal(path).message
    with pytest.raises(Exception, match="separate quantised q/k/v"):
        core_loads(path)


def test_a_file_with_a_missing_block_is_refused_as_the_core_cannot_load_it(engine, tmp_path):
    path = write(tmp_path / "dit.safetensors", without_block(bf16_state(), 1))
    assert "block 1" in refusal(path).message
    with pytest.raises(Exception, match="allowlist"):
        core_loads(path)


def test_a_file_whose_projections_are_float16_is_refused_for_want_of_bf16_or_int8(engine, tmp_path):
    state = {key: value.to(torch.float16) for key, value in bf16_state().items()}
    error = refusal(write(tmp_path / "dit.safetensors", state))
    assert "F16" in error.message
    assert "bf16 or int8 ConvRot" in error.message


def test_an_int8_projection_without_its_quantisation_descriptor_is_refused(engine, tmp_path):
    state = int8_state(bf16_state())
    del state["layers.0.proj.o.comfy_quant"]
    assert "layers.0.proj.o" in refusal(write(tmp_path / "dit.safetensors", state)).message


@pytest.mark.parametrize("listing", [
    "flux2_klein_9b.keys.txt",
    "flux3_image_klein_bf16.keys.txt",
    "krea2_turbo_bf16.keys.txt",
    "qwen_image21.keys.txt",
    "ideogram46_bf16.keys.txt",
])
def test_a_file_of_another_family_is_refused_and_the_core_names_another_family(engine, tmp_path, listing):
    keys = (LISTINGS / listing).read_text().split()
    path = write(tmp_path / "other.safetensors", {key: torch.zeros(1) for key in keys})
    assert "not a MOSS-Image" in refusal(path).message
    assert family_from_keys(set(keys), lambda key: None).family != "moss_image"


def test_a_file_that_is_not_safetensors_is_refused(engine, tmp_path):
    path = tmp_path / "dit.ckpt"
    path.write_bytes(b"PK\x03\x04" + bytes(64))
    assert "safetensors" in refusal(path).message


def test_a_safetensors_file_cut_short_is_refused(engine, tmp_path):
    path = write(tmp_path / "dit.safetensors", bf16_state())
    with open(path, "r+b") as handle:
        handle.truncate(path.stat().st_size - 1)
    assert "incomplete" in refusal(path).message


def loaded_step(adapter, path):
    model = io().load_denoiser(path)
    stored = model.layers[0].proj["qkv"].weight.dtype
    injection = inject_everywhere(adapter, model, 4, 4.0)
    x, context = tiny_inputs(batch=2, dtype=model.compute_dtype)
    output = adapter.forward(model, x, torch.full((2,), SIGMA), conditioning(context, [5, 3])).float()
    output.pow(2).mean().backward()
    trained = {id(parameter) for parameter in injection.parameters()}
    base = [parameter for parameter in model.parameters() if id(parameter) not in trained]
    return stored, output.detach(), [parameter.grad for parameter in injection.parameters()], base


@pytest.mark.parametrize("quantised", [False, True])
def test_backward_through_a_loaded_bf16_or_int8_denoiser_reaches_every_lora_pair_and_no_base_weight(adapter, tmp_path, quantised):
    state = int8_state(bf16_state()) if quantised else bf16_state()
    stored, _output, gradients, base = loaded_step(adapter, write(tmp_path / "dit.safetensors", state))
    assert stored == (torch.int8 if quantised else torch.bfloat16)
    assert len(gradients) == 36
    assert all(gradient is not None and torch.isfinite(gradient).all() and gradient.abs().sum() > 0 for gradient in gradients)
    assert base and all(parameter.grad is None and not parameter.requires_grad for parameter in base)


def test_the_int8_denoiser_gives_nearly_the_output_and_lora_gradients_of_the_bf16_one(adapter, tmp_path):
    _, plain, plain_gradients, _ = loaded_step(adapter, write(tmp_path / "bf16.safetensors", bf16_state()))
    _, coded, coded_gradients, _ = loaded_step(adapter, write(tmp_path / "int8.safetensors", int8_state(bf16_state())))
    assert (coded - plain).abs().mean() < 0.05 * plain.abs().mean()
    for coded_gradient, plain_gradient in zip(coded_gradients, plain_gradients, strict=True):
        assert (coded_gradient - plain_gradient).float().norm() < 0.2 * plain_gradient.float().norm()


@pytest.mark.parametrize("listing", ["moss_image_sft_bf16.keys.txt", "moss_image_sft_int8_convrot_attn.keys.txt"])
def test_the_headers_of_the_published_bf16_and_int8_files_are_accepted(engine, tmp_path, listing):
    assert io().accepts(write_listing(tmp_path / "dit.safetensors", listing)) is None


def test_load_denoiser_returns_the_core_wrapper_with_frozen_weights(engine, denoiser_file):
    loaded = io().load_denoiser(denoiser_file)
    assert type(loaded).__name__ == "MossImage"
    assert loaded.compute_dtype == torch.bfloat16
    assert not any(parameter.requires_grad for parameter in loaded.parameters())


def test_load_denoiser_refuses_an_unusable_file_before_the_core_reads_its_tensors(engine, tmp_path, core_returns):
    core_returns(None)
    path = write(tmp_path / "dit.safetensors", split_state(int8_state(bf16_state()), quantised=True))
    errors = importlib.import_module("engine.errors")
    with pytest.raises(errors.EngineError) as caught:
        io().load_denoiser(path)
    assert caught.value.error_class == "weights"


@pytest.mark.parametrize("function,component,missing", [
    ("load_denoiser", SimpleNamespace(), "module"),
    ("load_denoiser", SimpleNamespace(module=torch.nn.Linear(1, 1)), "compute_dtype"),
    ("load_vae", SimpleNamespace(compute_dtype=torch.bfloat16), "module"),
    ("load_vae", SimpleNamespace(module=SimpleNamespace(vae_type="flux2_ae", encode=never_called, decode=never_called)), "compute_dtype"),
    ("load_vae", SimpleNamespace(module=SimpleNamespace(vae_type="flux2_ae", encode=never_called), compute_dtype=torch.bfloat16), "decode"),
    ("load_vae", SimpleNamespace(module=SimpleNamespace(encode=never_called, decode=never_called), compute_dtype=torch.bfloat16), "vae_type"),
    ("load_text_encoder", SimpleNamespace(), "module"),
    ("load_text_encoder", SimpleNamespace(module=SimpleNamespace(role="qwen35_9b")), "encode"),
    ("load_text_encoder", SimpleNamespace(module=SimpleNamespace(encode=never_called)), "role"),
])
def test_a_loaded_component_without_an_attribute_the_engine_relies_on_is_a_core_contract_error(
    engine, denoiser_file, core_returns, function, component, missing,
):
    core_returns(component)
    errors = importlib.import_module("engine.errors")
    with pytest.raises(errors.EngineError) as caught:
        getattr(io(), function)(denoiser_file)
    assert caught.value.error_class == "core_contract"
    assert missing in caught.value.message


def test_load_vae_returns_the_core_wrapper_of_the_autoencoder_with_frozen_weights(engine, vae_file):
    loaded = io().load_vae(vae_file)
    assert loaded.module.vae_type == "flux2_ae"
    assert not any(parameter.requires_grad for parameter in loaded.module.parameters())


@pytest.mark.parametrize("card, dtype", [(False, torch.float32), (True, torch.bfloat16)])
def test_the_autoencoder_computes_in_float32_on_a_machine_without_a_graphics_card_and_in_its_own_precision_with_one(
    engine, vae_file, monkeypatch, card, dtype
):
    monkeypatch.setattr(torch.cuda, "is_available", lambda: card)
    loaded = io().load_vae(vae_file)
    assert loaded.compute_dtype == dtype
    assert {parameter.dtype for parameter in loaded.module.parameters()} == {dtype}


def test_widening_the_autoencoder_makes_it_compute_in_float32_and_decode_the_same_picture(engine, vae_file, monkeypatch):
    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    loaded = io().load_vae(vae_file)
    latents = torch.randn((1, 128, 2, 2), generator=torch.Generator().manual_seed(3))
    narrow = io().decode(loaded, latents)
    assert io().widen(loaded) is loaded
    assert loaded.compute_dtype == torch.float32
    assert {parameter.dtype for parameter in loaded.module.parameters()} == {torch.float32}
    torch.testing.assert_close(io().decode(loaded, latents), narrow, atol=0.05, rtol=0)


def test_load_vae_refuses_an_autoencoder_of_another_family(engine, vae_file, core_returns):
    core_returns(SimpleNamespace(module=SimpleNamespace(vae_type="flux_ae", encode=never_called, decode=never_called), compute_dtype=torch.bfloat16))
    errors = importlib.import_module("engine.errors")
    with pytest.raises(errors.EngineError) as caught:
        io().load_vae(vae_file)
    assert caught.value.error_class == "weights"
    assert "autoencoder" in caught.value.message


def test_encode_images_gives_the_latent_of_the_generation_path_and_decode_gives_back_its_pixels(engine, vae_file, denoiser_file):
    vae = io().load_vae(vae_file)
    generator = NativeGenerator(core_loads(denoiser_file), None, vae)
    pixels = torch.rand(2, 3, 32, 16, generator=torch.Generator().manual_seed(3)) * 2 - 1
    latents = io().encode_images(vae, pixels)
    assert latents.shape == (2, 128, 2, 1)
    assert torch.equal(latents, generator.encode_image(pixels))
    assert torch.equal(latents, io().encode_images(vae, pixels))
    decoded = io().decode(vae, latents)
    assert decoded.shape == (2, 3, 32, 16)
    assert decoded.dtype == torch.float32
    assert decoded.min() >= -1 and decoded.max() <= 1
    as_bytes = ((decoded + 1) * 127.5).round().to(torch.uint8).permute(0, 2, 3, 1).numpy()
    assert (as_bytes == generator.decode(latents)).all()


def test_decode_keeps_pixels_the_autoencoder_sends_out_of_range_between_minus_one_and_one(engine, vae_file, monkeypatch):
    vae = io().load_vae(vae_file)
    decode = vae.module.decode
    monkeypatch.setattr(vae.module, "decode", lambda latents: decode(latents) * 100)
    latents = torch.randn(1, 128, 2, 2, generator=torch.Generator().manual_seed(5))
    with torch.no_grad():
        raw = vae.module.decode(latents.to(vae.compute_dtype)).float()
    assert raw.min() < -1 and raw.max() > 1
    assert torch.equal(io().decode(vae, latents), raw.clamp(-1, 1))


@pytest.mark.parametrize("shape", [(3, 32, 32), (1, 4, 32, 32), (1, 3, 24, 32), (1, 3, 32, 40)])
def test_encode_images_refuses_pixels_that_are_not_rgb_batches_with_sides_in_multiples_of_16(engine, vae_file, shape):
    errors = importlib.import_module("engine.errors")
    with pytest.raises(errors.EngineError) as caught:
        io().encode_images(io().load_vae(vae_file), torch.zeros(shape))
    assert caught.value.error_class == "internal"


def test_load_text_encoder_returns_the_core_wrapper_of_the_caption_encoder(engine, tmp_path, monkeypatch):
    module = small_text_encoder(REAL_TEXT_DIM, 300)
    path = write(tmp_path / "te.safetensors", {key: value.to(torch.bfloat16) for key, value in module.state_dict().items()})
    monkeypatch.setattr(text_encoder_loader, "MossImageTokenizer", WordTokenizer)
    loaded = io().load_text_encoder(path)
    assert loaded.role == "qwen35_9b"
    assert not any(parameter.requires_grad for parameter in loaded.module.parameters())
    context, mask = io().encode_captions(loaded, ["a red cat", "dog"])
    assert context.shape == (2, 4, REAL_TEXT_DIM)
    assert mask.tolist() == [[True] * 4, [True, True, False, False]]


def test_load_text_encoder_refuses_a_text_encoder_of_another_family(engine, tmp_path, core_returns):
    core_returns(SimpleNamespace(module=SimpleNamespace(role="qwen3_8b", encode=never_called)))
    errors = importlib.import_module("engine.errors")
    with pytest.raises(errors.EngineError) as caught:
        io().load_text_encoder(tmp_path / "te.safetensors")
    assert caught.value.error_class == "weights"
    assert "text encoder" in caught.value.message


def test_encode_captions_pads_the_conditioning_the_generation_path_builds_one_prompt_at_a_time(engine, caption_encoder):
    path = MossImageClipTextEncoder(caption_encoder, device="cpu").encode_prompt("A cat", "")
    context, mask = io().encode_captions(caption_encoder, ["A cat", ""])
    positive, negative = path.embeds["context"], path.n_embeds["context"]
    assert (positive.shape[1], negative.shape[1]) == (12, 10)
    assert context.shape == (2, 12, TEXT_DIM)
    assert context.dtype == positive.dtype
    assert mask.dtype == torch.bool
    assert mask.sum(1).tolist() == [12, 10]
    assert torch.equal(context[0], positive[0])
    assert torch.equal(context[1, :10], negative[0])
    assert not context[1, 10:].any()
    assert not context.is_inference()


def test_the_padded_captions_condition_the_denoiser_as_the_unpadded_ones_do(engine, caption_encoder):
    path = MossImageClipTextEncoder(caption_encoder, device="cpu").encode_prompt("A cat", "")
    context, mask = io().encode_captions(caption_encoder, ["A cat", ""])
    denoiser = tiny_moss()
    x = torch.randn(2, denoiser.cfg.in_channels, 4, 4, generator=torch.Generator().manual_seed(1))
    sigma = torch.tensor([0.5, 0.5])
    with torch.no_grad():
        batched = denoiser(x, sigma, context, attention_mask=mask)
        one = denoiser(x[:1], sigma[:1], path.embeds["context"])
        other = denoiser(x[1:], sigma[1:], path.n_embeds["context"])
    torch.testing.assert_close(batched, torch.cat((one, other)))


def test_the_adapter_hands_the_padded_captions_over_as_the_conditioning_its_forward_takes(adapter, caption_encoder):
    path = MossImageClipTextEncoder(caption_encoder, device="cpu").encode_prompt("A cat", "")
    conditioning = adapter.encode_captions(caption_encoder, ["A cat", ""])
    denoiser = tiny_moss()
    x = torch.randn(2, denoiser.cfg.in_channels, 4, 4, generator=torch.Generator().manual_seed(1))
    sigma = torch.tensor([0.5, 0.5])
    with torch.no_grad():
        batched = adapter.forward(denoiser, x, sigma, conditioning)
        one = denoiser(x[:1], sigma[:1], path.embeds["context"])
        other = denoiser(x[1:], sigma[1:], path.n_embeds["context"])
    assert conditioning.mask.sum(1).tolist() == [12, 10]
    torch.testing.assert_close(batched, torch.cat((one, other)))


def test_the_padded_context_can_feed_a_trainable_layer(engine, caption_encoder):
    context, _ = io().encode_captions(caption_encoder, ["A cat"])
    layer = torch.nn.Linear(TEXT_DIM, 2)
    layer(context).sum().backward()
    assert layer.weight.grad is not None


class Placed:
    def __init__(self):
        self.devices = []

    def to(self, device):
        self.devices.append(device)
        return self


def test_move_places_the_text_encoder_and_the_denoiser_themselves_and_the_module_of_the_autoencoder(adapter):
    direct, inner = Placed(), Placed()
    wrapper = SimpleNamespace(module=inner, compute_dtype=torch.bfloat16)
    assert adapter.move(direct, "cuda:0") is direct
    assert adapter.move(wrapper, "cuda:0") is wrapper
    assert (direct.devices, inner.devices) == (["cuda:0"], ["cuda:0"])


def test_move_keeps_the_loaded_autoencoder_usable_on_the_processor(adapter, vae_file):
    vae = adapter.move(adapter.load_vae(vae_file), "cpu")
    assert adapter.encode_images(vae, torch.zeros(1, 3, 16, 16)).shape == (1, 128, 1, 1)


def model_file(component):
    variable = MODEL_FILES[component]
    if not os.environ.get(variable):
        pytest.skip(f"set {variable} to the {component} file")
    return Path(os.environ[variable])


@pytest.mark.requires_models
def test_the_real_denoiser_is_accepted_and_loads_frozen(engine):
    path = model_file("denoiser")
    assert io().accepts(path) is None
    loaded = io().load_denoiser(path)
    assert (loaded.cfg.dim, loaded.cfg.in_channels, loaded.cfg.text_dim) == (3072, 128, REAL_TEXT_DIM)
    assert not any(parameter.requires_grad for parameter in loaded.parameters())


@pytest.mark.requires_models
def test_the_real_text_encoder_gives_the_conditioning_of_the_generation_path(engine):
    loaded = io().load_text_encoder(model_file("text_encoder"))
    path = MossImageClipTextEncoder(loaded, device="cpu").encode_prompt("A cat", "")
    context, mask = io().encode_captions(loaded, ["A cat", ""])
    assert context.shape == (2, 12, REAL_TEXT_DIM)
    assert mask.sum(1).tolist() == [12, 10]
    assert torch.equal(context[0], path.embeds["context"][0])
    assert torch.equal(context[1, :10], path.n_embeds["context"][0])


@pytest.mark.requires_models
def test_the_real_autoencoder_reconstructs_a_smooth_picture(engine):
    vae = io().load_vae(model_file("vae"))
    ramp = torch.linspace(-0.8, 0.8, 256)
    pixels = torch.stack((ramp[None, :].expand(256, 256), ramp[:, None].expand(256, 256), -ramp[None, :].expand(256, 256)))[None]
    latents = io().encode_images(vae, pixels)
    assert latents.shape == (1, 128, 16, 16)
    assert (io().decode(vae, latents) - pixels).abs().mean() < 0.05


def prefixed_state():
    return {f"model.diffusion_model.{key}": value for key, value in bf16_state().items()}


FORMS = {
    "bf16": (bf16_state, "bf16"),
    "int8": (lambda: int8_state(bf16_state()), "int8_convrot"),
    "separate_qkv": (lambda: split_state(bf16_state(), quantised=False), "bf16"),
    "prefixed": (prefixed_state, "bf16"),
}


def fields_of(target):
    return (target.name, target.kind, target.in_features, target.out_features, target.stems)


@pytest.mark.parametrize("form", FORMS)
def test_the_layout_read_from_the_header_matches_the_targets_of_the_loaded_denoiser(adapter, tmp_path, form):
    build, expected = FORMS[form]
    path = write(tmp_path / "dit.safetensors", build())
    disk = importlib.import_module("backend.disk")

    layout = adapter.layout(path)
    loaded = adapter.lora_targets(io().load_denoiser(path))

    assert layout.format == expected
    assert [fields_of(target) for target in layout.targets] == [fields_of(target) for target in loaded]
    assert all(target.parent is None for target in layout.targets)
    assert disk.lora_file_bytes(layout.targets, 16) == disk.lora_file_bytes(loaded, 16)


@pytest.mark.parametrize("listing, expected", [
    ("moss_image_sft_bf16.keys.txt", "bf16"),
    ("moss_image_sft_int8_convrot_attn.keys.txt", "int8_convrot"),
])
def test_the_layout_of_the_published_bf16_and_int8_headers_has_the_published_targets(adapter, tmp_path, listing, expected):
    layout = adapter.layout(write_listing(tmp_path / "dit.safetensors", listing))

    assert layout.format == expected
    assert len(layout.targets) == 4 * PUBLISHED_DEPTH
    assert [fields_of(target) for target in layout.targets] == [fields_of(target) for target in adapter.lora_targets(published_size_moss())]
