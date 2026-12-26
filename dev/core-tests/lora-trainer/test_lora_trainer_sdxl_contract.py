import importlib
import json
import re
import shutil
from pathlib import Path

import pytest
import torch
from safetensors.torch import load_file, save_file

from scripts.preset_render import load_all_presets
from src.features.forms.binding import bind_form
from src.features.models.form_refs import make_model_ref
from src.pipelines.models import BaseModel
from src.pipelines.pipes.checkpoint_loader.sdxl import sdxl_model
from src.pipelines.pipes.checkpoint_loader.sdxl.sdxl_clip import SDXLClipTextEncoder
from src.pipelines.pipes.generator.sdxl.model_wrapper import SDXLModelWrapper
from src.pipelines.pipes.generator.sdxl.sampler_config import SDXLSamplerConfig
from test_lora_trainer_moss_io import caption_encoder, vae_file  # noqa: F401
from test_lora_trainer_support import engine  # noqa: F401
from test_lora_trainer_tiny_run import cache_files, checkpoint_steps, denoiser_128, events, finished, lora_weights, make_run, of_type, run  # noqa: F401
from vendor.k_diffusion import sampling as k_sampling
from vendor.k_diffusion.external import CompVisDenoiser

CLIP_WIDTH, OPEN_CLIP_WIDTH = 32, 64
CONTEXT = CLIP_WIDTH + OPEN_CLIP_WIDTH
TIME_WIDTH = 32
SIZE_WIDTH = OPEN_CLIP_WIDTH + 6 * TIME_WIDTH
STAGE_COUNT = 11
TARGETS = STAGE_COUNT * 12
RANK = 4
SIGMA = torch.tensor([0.6])
TOLERANCE = {"rtol": 1e-3, "atol": 1e-4}
TINY = {
    "unet": {
        "block_out_channels": [32, 64, 64], "transformer_layers_per_block": [1, 1, 1], "attention_head_dim": [1, 2, 2],
        "cross_attention_dim": CONTEXT, "addition_time_embed_dim": TIME_WIDTH, "projection_class_embeddings_input_dim": SIZE_WIDTH,
    },
    "vae": {"block_out_channels": [32, 32, 32, 32]},
    "text_encoder": {"hidden_size": CLIP_WIDTH, "projection_dim": CLIP_WIDTH, "intermediate_size": 32, "num_attention_heads": 2, "num_hidden_layers": 2},
    "text_encoder_2": {
        "hidden_size": OPEN_CLIP_WIDTH, "projection_dim": OPEN_CLIP_WIDTH, "intermediate_size": 32, "num_attention_heads": 2, "num_hidden_layers": 2,
    },
}
RESNET = (
    ("norm1", "in_layers.0"), ("conv1", "in_layers.2"), ("norm2", "out_layers.0"), ("conv2", "out_layers.3"),
    ("time_emb_proj", "emb_layers.1"), ("conv_shortcut", "skip_connection"),
)
UNET_ENDS = (
    ("time_embedding.linear_1", "time_embed.0"), ("time_embedding.linear_2", "time_embed.2"), ("add_embedding.linear_1", "label_emb.0.0"),
    ("add_embedding.linear_2", "label_emb.0.2"), ("conv_in", "input_blocks.0.0"), ("conv_norm_out", "out.0"), ("conv_out", "out.2"),
)
VAE_ATTENTION = (("group_norm", "norm"), ("to_q", "q"), ("to_k", "k"), ("to_v", "v"), ("to_out.0", "proj_out"))
OPEN_CLIP = (
    ("layer_norm1", "ln_1"), ("layer_norm2", "ln_2"), ("mlp.fc1", "mlp.c_fc"), ("mlp.fc2", "mlp.c_proj"), ("self_attn.out_proj", "attn.out_proj"),
)


def renamed(name, pairs):
    for old, new in pairs:
        if name.startswith(f"{old}."):
            return new + name[len(old):]
    return name


def unet_key(key):
    found = re.fullmatch(r"(down|up)_blocks\.(\d)\.(\w+)\.(\d)\.(.+)", key)
    if found:
        side, block, kind, index, rest = found[1], int(found[2]), found[3], int(found[4]), found[5]
        if kind == "downsamplers":
            return f"input_blocks.{3 * (block + 1)}.0.{rest.replace('conv', 'op')}"
        if kind == "upsamplers":
            return f"output_blocks.{3 * block + 2}.2.{rest}"
        place = f"input_blocks.{3 * block + index + 1}" if side == "down" else f"output_blocks.{3 * block + index}"
        return f"{place}.0.{renamed(rest, RESNET)}" if kind == "resnets" else f"{place}.1.{rest}"
    found = re.fullmatch(r"mid_block\.(\w+)\.(\d)\.(.+)", key)
    if found:
        return f"middle_block.{2 * int(found[2])}.{renamed(found[3], RESNET)}" if found[1] == "resnets" else f"middle_block.1.{found[3]}"
    return renamed(key, UNET_ENDS)


def vae_key(key):
    key = key.replace("conv_shortcut", "nin_shortcut").replace("conv_norm_out", "norm_out")
    key = re.sub(r"mid_block\.resnets\.(\d)", lambda found: f"mid.block_{int(found[1]) + 1}", key)
    found = re.fullmatch(r"(encoder|decoder)\.mid_block\.attentions\.0\.(.+)", key)
    if found:
        return f"{found[1]}.mid.attn_1.{renamed(found[2], VAE_ATTENTION)}"
    key = re.sub(r"down_blocks\.(\d)", r"down.\1", key)
    key = re.sub(r"up_blocks\.(\d)", lambda found: f"up.{3 - int(found[1])}", key)
    return re.sub(r"(down|up)samplers\.0", r"\1sample", key.replace("resnets", "block"))


def open_clip_state(state):
    found, parts = {}, {}
    for key, value in state.items():
        key = key.removeprefix("text_model.")
        layer = re.fullmatch(r"encoder\.layers\.(\d+)\.(.+)", key)
        if key == "text_projection.weight":
            found["text_projection"] = value.T
        elif layer and (part := re.fullmatch(r"self_attn\.([qkv])_proj\.(weight|bias)", layer[2])):
            parts.setdefault((layer[1], part[2]), {})[part[1]] = value
        elif layer:
            found[f"transformer.resblocks.{layer[1]}.{renamed(layer[2], OPEN_CLIP)}"] = value
        else:
            names = {"token_embedding.weight": "token_embedding.weight", "position_embedding.weight": "positional_embedding"}
            found[names.get(key.removeprefix("embeddings."), key.replace("final_layer_norm", "ln_final"))] = value
    for (layer, kind), split in parts.items():
        found[f"transformer.resblocks.{layer}.attn.in_proj_{kind}"] = torch.cat([split[name] for name in "qkv"])
    return found


def checkpoint_state(config, dtype):
    from diffusers import AutoencoderKL, UNet2DConditionModel
    from transformers import CLIPTextConfig, CLIPTextModel, CLIPTextModelWithProjection

    torch.manual_seed(0)
    unet = UNet2DConditionModel.from_config(UNet2DConditionModel.load_config(config, subfolder="unet"))
    vae = AutoencoderKL.from_config(AutoencoderKL.load_config(config, subfolder="vae"))
    clip = CLIPTextModel(CLIPTextConfig.from_pretrained(config, subfolder="text_encoder"))
    open_clip = CLIPTextModelWithProjection(CLIPTextConfig.from_pretrained(config, subfolder="text_encoder_2"))
    state = {f"model.diffusion_model.{unet_key(key)}": value for key, value in unet.state_dict().items()}
    for key, value in vae.state_dict().items():
        name = vae_key(key)
        square = ".attn_1." in name and value.ndim == 2
        state[f"first_stage_model.{name}"] = value[..., None, None] if square else value
    for key, value in clip.state_dict().items():
        state[f"conditioner.embedders.0.transformer.text_model.{key.removeprefix('text_model.')}"] = value
    state |= {f"conditioner.embedders.1.model.{key}": value for key, value in open_clip_state(open_clip.state_dict()).items()}
    return {key: value.to(torch.bfloat16).to(dtype).contiguous().clone() for key, value in state.items() if "position_ids" not in key}


@pytest.fixture(scope="module")
def tiny_config(tmp_path_factory):
    folder = tmp_path_factory.mktemp("sdxl") / "config"
    shutil.copytree(sdxl_model.SDXL_BASE_PIPELINE_CONFIG, folder)
    for part, changes in TINY.items():
        path = folder / part / "config.json"
        path.write_text(json.dumps(json.loads(path.read_text()) | changes))
    return str(folder)


@pytest.fixture(scope="module")
def checkpoint(tiny_config):
    path = Path(tiny_config).parent / "sdxl.safetensors"
    save_file(checkpoint_state(tiny_config, torch.float16), str(path))
    return path


@pytest.fixture
def adapter(engine, tiny_config, monkeypatch):  # noqa: F811
    found = importlib.import_module("engine.families").get("sdxl")
    io, family = (importlib.import_module(f"engine.families.{name}") for name in ("sdxl_io", "sdxl"))
    monkeypatch.setattr(io, "STAGES", tuple((stage, place, 1) for stage, place, _depth in io.STAGES))
    monkeypatch.setattr(io, "SIZE_WIDTH", SIZE_WIDTH)
    monkeypatch.setattr(io, "pipeline_config", lambda: tiny_config)
    monkeypatch.setattr(family, "POOLED_WIDTH", OPEN_CLIP_WIDTH)
    monkeypatch.setattr(sdxl_model, "SDXL_BASE_PIPELINE_CONFIG", tiny_config)
    return found


def core_model(path, loras=()):
    config = {"path": str(path), "device": "cpu", "dtype": "float32", "nsfw": True, "loras": [{"file_path": str(lora), "weight": 1.0} for lora in loras]}
    model = sdxl_model.SDXLModel(None, config)
    model.load()
    return model.pipe


def latents_of(batch=1, height=8, width=8, seed=0):
    return torch.randn(batch, 4, height, width, generator=torch.Generator().manual_seed(seed))


def caption(chunks=1, seed=0):
    return {"context": torch.randn(77 * chunks + 1, CONTEXT, generator=torch.Generator().manual_seed(seed))}


def conditioning(*rows):
    return importlib.import_module("engine.families").pack(rows or (caption(),))


def core_wrapper(pipe, positive, negative, cfg, shape):
    height, width = (side * 8 for side in shape[-2:])
    sizes = torch.tensor([[height, width, 0, 0, height, width]], dtype=torch.float32)
    rows = [row["context"] for row in ((positive,) if negative is None else (negative, positive))]
    return SDXLModelWrapper(
        pipe.unet, pipe.scheduler, torch.stack([row[1:] for row in rows]), torch.stack([row[0, :OPEN_CLIP_WIDTH] for row in rows]),
        sizes.repeat(len(rows), 1), 4, cfg, do_classifier_free_guidance=negative is not None,
    )


def inject_everywhere(adapter, model, seed=0, std=0.2, kind="lora"):
    injection = importlib.import_module("engine.lora").inject(adapter.lora_targets(model), RANK, 2.0, kind=kind, factor=4)
    generator = torch.Generator().manual_seed(seed)
    with torch.no_grad():
        for parameter in injection.parameters():
            parameter.copy_(torch.randn(parameter.shape, generator=generator) * std)
    return injection


def test_the_core_configuration_is_found_where_the_core_keeps_it(engine):  # noqa: F811
    assert importlib.import_module("engine.families.sdxl_io").pipeline_config() == sdxl_model.SDXL_BASE_PIPELINE_CONFIG


def test_the_core_loads_the_exported_lora_and_reproduces_the_trained_model(adapter, checkpoint, tmp_path):
    model = adapter.load_denoiser(checkpoint).float()
    x, row = latents_of(height=8, width=16), caption()
    step = importlib.import_module("engine.families.sdxl").timesteps(SIGMA)
    injection = inject_everywhere(adapter, model)
    with torch.no_grad():
        trained = adapter.forward(model, x, SIGMA, conditioning(row))
        with injection.disabled():
            untouched = adapter.forward(model, x, SIGMA, conditioning(row))
    path = tmp_path / "lora.safetensors"
    save_file(injection.state_dict(), str(path))

    with torch.no_grad():
        base = core_wrapper(core_model(checkpoint), row, None, 1.0, x.shape).apply_model(x, step)
        reproduced = core_wrapper(core_model(checkpoint, [path]), row, None, 1.0, x.shape).apply_model(x, step)

    assert len(injection.state_dict()) == 3 * TARGETS
    assert (trained - untouched).abs().max() > 1e-2
    torch.testing.assert_close(untouched, base, **TOLERANCE)
    torch.testing.assert_close(reproduced, trained, **TOLERANCE)


def test_captions_of_different_lengths_give_what_each_gives_alone(adapter, checkpoint):
    model = adapter.load_denoiser(checkpoint).float()
    rows = caption(), caption(2, seed=1)
    x, sigma = latents_of(2), torch.tensor([0.3, 0.8])
    with torch.no_grad():
        together = adapter.forward(model, x, sigma, conditioning(*rows))
        alone = [adapter.forward(model, x[index:index + 1], sigma[index:index + 1], conditioning(row)) for index, row in enumerate(rows)]

    torch.testing.assert_close(together, torch.cat(alone), **TOLERANCE)


def test_the_noise_follows_the_schedule_the_core_generates_with(adapter, checkpoint):
    kept = core_model(checkpoint).scheduler.alphas_cumprod
    latents, noise = latents_of(3), latents_of(3, seed=1)
    sigma = torch.tensor([0.001, 0.5, 1.0])
    levels = kept[torch.tensor([0, 499, 999])].reshape(-1, 1, 1, 1)

    torch.testing.assert_close(adapter.noisy_input(latents, noise, sigma), levels.sqrt() * latents + (1 - levels).sqrt() * noise, **TOLERANCE)
    torch.testing.assert_close(adapter.target(latents, noise), noise)


@pytest.mark.parametrize("cfg", [1.0, 5.0])
def test_a_sample_is_the_one_the_sampler_of_the_core_draws(adapter, checkpoint, cfg):
    model = adapter.load_denoiser(checkpoint).float()
    positive, negative, shape, steps = caption(), caption(seed=1), (1, 4, 8, 8), 4

    drawn = adapter.sample(model, conditioning(positive), conditioning(negative), shape, steps, cfg, 1.0, 7)

    denoiser = CompVisDenoiser(core_wrapper(core_model(checkpoint), positive, negative if cfg > 1 else None, cfg, shape), quantize=True)
    sigmas = SDXLSamplerConfig.generate_sigmas("karras", steps, denoiser, "cpu")
    noise = torch.randn(shape, generator=torch.Generator().manual_seed(7))
    with torch.no_grad():
        expected = k_sampling.sample_dpmpp_2m(denoiser, noise * sigmas[0], sigmas, disable=True)
    torch.testing.assert_close(adapter.schedule(steps, 1.0, shape), sigmas, **TOLERANCE)
    torch.testing.assert_close(drawn, expected, rtol=1e-2, atol=1e-2)


def test_checkpointed_blocks_give_the_same_gradients_and_only_the_loras_have_one(adapter, checkpoint):
    memory = importlib.import_module("engine.memory")

    def gradients(checkpointed):
        model = adapter.load_denoiser(checkpoint).float()
        injection = inject_everywhere(adapter, model, std=0.05)
        blocks = adapter.blocks(model)
        restore = memory.enable_checkpointing(blocks) if checkpointed else None
        assert len(blocks) == STAGE_COUNT
        assert all(isinstance(block, memory.CheckpointedBlock) == checkpointed for block in blocks)
        latents, noise = latents_of(), latents_of(seed=1)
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


def test_the_file_header_announces_the_loras_the_loaded_model_receives(adapter, checkpoint):
    layout = adapter.layout(checkpoint)
    model = adapter.load_denoiser(checkpoint)

    assert layout.format == "fp16"
    assert {parameter.dtype for parameter in model.parameters()} == {torch.bfloat16}
    assert len(layout.targets) == TARGETS
    assert {(target.stems, target.in_features, target.out_features) for target in layout.targets} == {
        (target.stems, target.in_features, target.out_features) for target in adapter.lora_targets(model)}


@pytest.mark.parametrize("text", ["", "a red cat", "a red cat on the roof " * 14, "cat " * 75])
def test_a_caption_is_encoded_as_the_core_encodes_the_prompt(adapter, checkpoint, text):
    pipe = core_model(checkpoint)
    core = SDXLClipTextEncoder(
        None, BaseModel.SDXL, pipe.text_encoder, pipe.text_encoder_2, pipe.tokenizer, pipe.tokenizer_2, clip_skip=2, device="cpu",
    ).encode_prompt(text, text)

    (row,) = adapter.encode_captions(adapter.load_text_encoder(checkpoint), [text]).rows()

    context = row["context"]
    torch.testing.assert_close(context[0, :OPEN_CLIP_WIDTH], core.embeds["pooled"][0], **TOLERANCE)
    torch.testing.assert_close(context[1:], core.embeds["embeds"][0], **TOLERANCE)
    assert len(context) % 77 == 1


def test_brackets_in_a_caption_are_read_as_text(adapter, checkpoint):
    pipe = core_model(checkpoint)
    core = SDXLClipTextEncoder(
        None, BaseModel.SDXL, pipe.text_encoder, pipe.text_encoder_2, pipe.tokenizer, pipe.tokenizer_2, clip_skip=2, device="cpu",
    ).encode_prompt(r"a cat \(red\)", "")

    context = adapter.encode_captions(adapter.load_text_encoder(checkpoint), ["a cat (red)"]).context[0]

    torch.testing.assert_close(context[1:], core.embeds["embeds"][0], **TOLERANCE)


def test_latents_carry_the_scale_of_the_core_and_decode_undoes_it(adapter, checkpoint):
    vae, core = adapter.load_vae(checkpoint), core_model(checkpoint).vae
    pixels = torch.rand(1, 3, 32, 48, generator=torch.Generator().manual_seed(0)) * 2 - 1
    with torch.no_grad():
        expected = core.encode(pixels).latent_dist.mean * core.config.scaling_factor
        shown = core.decode(expected / core.config.scaling_factor).sample.clamp(-1, 1)

    latents = adapter.encode_images(vae, pixels)

    assert latents.shape == (1, 4, 4, 6) and latents.dtype == torch.float32
    torch.testing.assert_close(latents, expected, **TOLERANCE)
    torch.testing.assert_close(adapter.decode(vae, latents), shown, **TOLERANCE)


def test_the_load_test_fills_the_sdxl_preset_the_core_ships(adapter, tmp_path):
    recipe = adapter.load_test
    preset = {preset.id: preset for preset in load_all_presets(include_plugins=False)[0]}[recipe.preset_id]
    form = recipe.form_data(denoiser="checkpoint-id", text_encoder="checkpoint-id", vae="checkpoint-id", lora="lora-id")

    bound = bind_form(preset, recipe.mode, form_name=None, raw_form_data=form, user_id=None, storage_dir=str(tmp_path))

    assert preset.name == recipe.preset_name
    assert bound.values["model"] == make_model_ref("checkpoint-id")
    assert bound.values["loras"] == [{"model": make_model_ref("lora-id"), "strength": 1.0}]
    assert not [name for name in form if name in bound.stripped or name in bound.admin_pinned]


def test_a_whole_run_trains_draws_samples_and_reuses_its_caches(adapter, checkpoint, make_run):  # noqa: F811
    changes = {
        "family": "sdxl", "samples.every_steps": 4, "samples.steps": 2, "samples.cfg": 2.0, "checkpoints.every_steps": 4,
        "weights.denoiser.format": "fp16", "noise.uniform_ratio": 1.0, "buckets.area": 64 * 64,
        **{f"weights.{role}.path": str(checkpoint) for role in ("denoiser", "text_encoder", "vae")},
    }
    run_dir = make_run(**{key.replace(".", "__"): value for key, value in changes.items()})

    run(run_dir)

    found = events(run_dir)
    assert finished(run_dir)["status"] == "done", finished(run_dir)
    assert checkpoint_steps(run_dir) == [4]
    assert of_type(found, "sample")
    assert all(torch.isfinite(torch.tensor(event["loss"])) for event in of_type(found, "progress"))
    assert all(load_file(path)["context"].shape == (78, CONTEXT) for path in cache_files(run_dir, "text"))
    ups = [tensor for key, tensor in lora_weights(run_dir, 4).items() if key.endswith("lora_up.weight")]
    assert len(ups) == TARGETS and all(tensor.abs().sum() > 0 for tensor in ups)
