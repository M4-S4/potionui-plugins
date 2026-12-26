import json
import struct

import pytest

DTYPE_BYTES = {"BF16": 2, "F16": 2, "F32": 4, "I8": 1, "U8": 1, "F8_E4M3": 1}
DIM, FFN, DEPTH = 8, 12, 2
PUBLISHED = {"dim": 3072, "ffn_dim": 8192, "depth": 42}
SIGNATURE = "shared_block_modulation.weight"
DESCRIPTOR = "comfy_quant"
DESCRIPTOR_SIZE = 72
SPLIT_PARTS = ("q", "k", "v")


def shapes(dim, ffn):
    return {"qkv": [3 * dim, dim], "o": [dim, dim], "ffn_up_gate": [2 * ffn, dim], "ffn_down": [dim, ffn]}


def write_header_file(path, entries):
    header = {}
    offset = 0
    for key, (dtype, shape) in entries.items():
        size = DTYPE_BYTES[dtype]
        for dim in shape:
            size *= dim
        header[key] = {"dtype": dtype, "shape": shape, "data_offsets": [offset, offset + size]}
        offset += size
    raw = json.dumps(header).encode("utf-8")
    with open(path, "wb") as handle:
        handle.write(struct.pack("<Q", len(raw)))
        handle.write(raw)
        handle.truncate(8 + len(raw) + offset)
    return path


def moss_entries(dim=DIM, ffn_dim=FFN, depth=DEPTH, int8_blocks=(), split=False):
    entries = {SIGNATURE: ("BF16", [6 * dim, dim])}
    for index in range(depth):
        for name, shape in shapes(dim, ffn_dim).items():
            key = f"layers.{index}.proj.{name}"
            if split and name == "qkv":
                for part in SPLIT_PARTS:
                    entries[f"layers.{index}.proj.{part}.weight"] = ("BF16", [dim, dim])
            elif index in int8_blocks:
                entries[f"{key}.weight"] = ("I8", shape)
                entries[f"{key}.weight_scale"] = ("F32", [shape[0], 1])
                entries[f"{key}.{DESCRIPTOR}"] = ("U8", [DESCRIPTOR_SIZE])
            else:
                entries[f"{key}.weight"] = ("BF16", shape)
    return entries


def moss_file(path, **options):
    return write_header_file(path, moss_entries(**options))


def int8_file(path, **options):
    return moss_file(path, int8_blocks=range(options.get("depth", DEPTH)), **options)


class FakeCatalogue:
    def __init__(self, directory):
        self.directory = directory
        self.models = {}
        self.visible = {}

    def add(self, model_id, model_type, sha256="a" * 64, build=None, folder=False, present=True, visible_to=()):
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / f"{model_id}.safetensors"
        if folder:
            path.mkdir()
        elif build is not None:
            build(path)
        else:
            path.write_bytes(b"weights")
        self.models[model_id] = {"path": path if present else None, "model_type": model_type, "sha256": sha256, "folder": folder}
        for user_id in visible_to:
            self.visible.setdefault(user_id, set()).add(model_id)
        return path

    def move(self, model_id, path):
        self.models[model_id]["path"].rename(path)
        self.models[model_id]["path"] = path

    def resolve(self, model_id):
        from src.plugin_api.models import ModelFileUnavailable, ModelNotFoundException

        model = self.models.get(model_id)
        if model is None:
            raise ModelNotFoundException(f"Model '{model_id}' not found")
        if model["path"] is None:
            raise ModelFileUnavailable(f"model '{model_id}' has no present copy reachable on any root")
        return model["path"]

    def for_path(self, path, admin=False):
        for model_id, model in self.models.items():
            if model["path"] is not None and str(model["path"]) == str(path):
                record = {"id": model_id, "filename": model["path"].name, "model_type": model["model_type"]}
                if admin:
                    record.update(sha256=model["sha256"], is_directory=model["folder"])
                return record
        return None

    def for_sha256(self, sha256, admin=False, **_):
        for model_id, model in self.models.items():
            if model["sha256"] == sha256 and model["path"] is not None:
                return self.for_path(model["path"], admin=admin)
        return None

    def visible_ids(self, user_id):
        return sorted(self.visible.get(user_id, ()))


@pytest.fixture
def catalogue(tmp_path, monkeypatch):
    from src.plugin_api import models

    fake = FakeCatalogue(tmp_path / "models")
    monkeypatch.setattr(models, "resolve_model_file", fake.resolve)
    monkeypatch.setattr(models, "model_for_path", fake.for_path)
    monkeypatch.setattr(models, "visible_model_ids", fake.visible_ids)
    monkeypatch.setattr(models, "model_for_sha256", fake.for_sha256)
    return fake


KLEIN_HIDDEN, KLEIN_MLP, KLEIN_DOUBLES, KLEIN_SINGLES = 8, 12, 2, 3


def klein_shapes(hidden=KLEIN_HIDDEN, mlp=KLEIN_MLP):
    double = {"attn.qkv": [3 * hidden, hidden], "attn.proj": [hidden, hidden], "mlp.0": [2 * mlp, hidden], "mlp.2": [hidden, mlp]}
    single = {"linear1": [3 * hidden + 2 * mlp, hidden], "linear2": [hidden, hidden + mlp]}
    return double, single


def klein_entries(doubles=KLEIN_DOUBLES, singles=KLEIN_SINGLES, dtype="BF16", prefix="", guidance=False):
    double, single = klein_shapes()
    entries = {
        f"{prefix}double_stream_modulation_img.lin.weight": ("BF16", [6 * KLEIN_HIDDEN, KLEIN_HIDDEN]),
        f"{prefix}img_in.weight": ("BF16", [KLEIN_HIDDEN, 128]),
    }
    if guidance:
        entries[f"{prefix}guidance_in.in_layer.weight"] = ("BF16", [KLEIN_HIDDEN, 256])
    for index in range(doubles):
        for stream in ("img", "txt"):
            for name, shape in double.items():
                entries[f"{prefix}double_blocks.{index}.{stream}_{name}.weight"] = (dtype, shape)
    for index in range(singles):
        for name, shape in single.items():
            entries[f"{prefix}single_blocks.{index}.{name}.weight"] = (dtype, shape)
    return entries


def klein_file(path, **options):
    return write_header_file(path, klein_entries(**options))


Z_IMAGE_DIM, Z_IMAGE_FFN, Z_IMAGE_REFINERS, Z_IMAGE_DEPTH = 3840, 10240, 2, 3


def z_image_entries(dim=Z_IMAGE_DIM, ffn=Z_IMAGE_FFN, depth=Z_IMAGE_DEPTH, dtype="BF16", refiner_dtype="BF16", descriptor=True, prefix=""):
    projections = {
        "attention.qkv": [3 * dim, dim], "attention.out": [dim, dim], "feed_forward.w1": [ffn, dim], "feed_forward.w2": [dim, ffn],
        "feed_forward.w3": [ffn, dim],
    }
    entries = {
        f"{prefix}cap_embedder.1.weight": ("BF16", [dim, 2560]),
        f"{prefix}x_embedder.weight": ("BF16", [dim, 64]),
        f"{prefix}cap_pad_token": ("BF16", [1, dim]),
    }
    for blocks, count, stored in (
        ("noise_refiner", Z_IMAGE_REFINERS, refiner_dtype), ("context_refiner", Z_IMAGE_REFINERS, refiner_dtype), ("layers", depth, dtype),
    ):
        for index in range(count):
            for name, shape in projections.items():
                key = f"{prefix}{blocks}.{index}.{name}"
                entries[f"{key}.weight"] = (stored, shape)
                if stored == "I8" and descriptor:
                    entries[f"{key}.{DESCRIPTOR}"] = ("U8", [DESCRIPTOR_SIZE])
    return entries


def z_image_file(path, **options):
    return write_header_file(path, z_image_entries(**options))


FLUX3_HIDDEN, FLUX3_MLP, FLUX3_DEPTH, FLUX3_SINGLES = 8, 12, 2, 3


def flux3_entries(dtype="BF16", split=False, distilled=False, descriptor=True, prefix=""):
    hidden, mlp = FLUX3_HIDDEN, FLUX3_MLP
    attention = {name: [hidden, hidden] for name in ("q_proj", "k_proj", "v_proj")} if split else {"qkv": [3 * hidden, hidden]}
    projections = {**attention, "mlp_in": [2 * mlp, hidden], "attn_out": [hidden, hidden], "mlp_out": [hidden, mlp]}
    entries = {f"{prefix}emb_in.image.weight": ("BF16", [hidden, 128]), f"{prefix}txt_in.weight": ("BF16", [hidden, 20480])}
    if distilled:
        entries[f"{prefix}ref_time_in.in_layer.weight"] = ("BF16", [hidden, 256])
    for blocks, count in (
        ("content_mode_blocks.image", FLUX3_DEPTH), ("content_mode_blocks.image_cond", FLUX3_DEPTH), ("txt_mode_blocks", FLUX3_DEPTH),
        ("single_blocks", FLUX3_SINGLES),
    ):
        for index in range(count):
            for name, shape in projections.items():
                key = f"{prefix}{blocks}.{index}.{name}"
                entries[f"{key}.weight"] = (dtype, shape)
                if dtype == "I8" and descriptor:
                    entries[f"{key}.{DESCRIPTOR}"] = ("U8", [DESCRIPTOR_SIZE])
    return entries


def flux3_file(path, **options):
    return write_header_file(path, flux3_entries(**options))


ANIMA_DIM, ANIMA_FFN, ANIMA_TEXT, ANIMA_DEPTH = 8, 32, 4, 3


def anima_entries(dtype="BF16", descriptor=True, prefix="", depth=ANIMA_DEPTH):
    dim, ffn, text = ANIMA_DIM, ANIMA_FFN, ANIMA_TEXT
    projections = {
        **{f"self_attn.{name}": [dim, dim] for name in ("q_proj", "k_proj", "v_proj", "output_proj")},
        "cross_attn.q_proj": [dim, dim], "cross_attn.k_proj": [dim, text], "cross_attn.v_proj": [dim, text], "cross_attn.output_proj": [dim, dim],
        "mlp.layer1": [ffn, dim], "mlp.layer2": [dim, ffn],
    }
    entries = {
        f"{prefix}llm_adapter.embed.weight": ("BF16", [32128, text]),
        f"{prefix}llm_adapter.blocks.0.cross_attn.q_proj.weight": ("BF16", [text, text]),
        f"{prefix}x_embedder.proj.1.weight": ("BF16", [dim, 68]),
    }
    for index in range(depth):
        for name, shape in projections.items():
            key = f"{prefix}blocks.{index}.{name}"
            entries[f"{key}.weight"] = (dtype, shape)
            if dtype == "I8" and descriptor:
                entries[f"{key}.{DESCRIPTOR}"] = ("U8", [DESCRIPTOR_SIZE])
    return entries


def anima_file(path, **options):
    return write_header_file(path, anima_entries(**options))


QWEN21_DIM, QWEN21_TEXT, QWEN21_DEPTH = 8, 4, 3


def qwen_image21_entries(dtype="BF16", descriptor=True, prefix="", split=False):
    dim, ffn = QWEN21_DIM, 3 * QWEN21_DIM
    gate = {"img_mlp.gate_layer": [ffn, dim], "img_mlp.proj": [ffn, dim]} if split else {"img_mlp.gate_up": [2 * ffn, dim]}
    projections = {**{f"attn.{name}": [dim, dim] for name in ("to_q", "to_k", "to_v", "to_out.0")}, **gate, "img_mlp.out": [dim, ffn]}
    entries = {
        f"{prefix}img_in.weight": ("BF16", [dim, 64]),
        f"{prefix}modulation.1.weight": ("BF16", [4 * dim, dim]),
        f"{prefix}txt_in.text_norm.weight": ("BF16", [QWEN21_TEXT]),
    }
    for index in range(QWEN21_DEPTH):
        for name, shape in projections.items():
            key = f"{prefix}transformer_blocks.{index}.{name}"
            entries[f"{key}.weight"] = (dtype, shape)
            if dtype == "I8" and descriptor:
                entries[f"{key}.{DESCRIPTOR}"] = ("U8", [DESCRIPTOR_SIZE])
    return entries


def qwen_image21_file(path, **options):
    return write_header_file(path, qwen_image21_entries(**options))


KREA2_DIM, KREA2_KV, KREA2_FFN, KREA2_DEPTH = 8, 2, 12, 3


def krea2_entries(dtype="BF16", descriptor=True, prefix=""):
    dim, kv, ffn = KREA2_DIM, KREA2_KV, KREA2_FFN
    projections = {
        "attn.wq": [dim, dim], "attn.wk": [kv, dim], "attn.wv": [kv, dim], "attn.gate": [dim, dim], "attn.wo": [dim, dim],
        "mlp.gate": [ffn, dim], "mlp.up": [ffn, dim], "mlp.down": [dim, ffn],
    }
    entries = {
        f"{prefix}first.weight": ("F32", [dim, 64]),
        f"{prefix}txtmlp.1.weight": ("F32", [dim, 4]),
        f"{prefix}txtfusion.projector.weight": ("BF16", [1, 12]),
        f"{prefix}txtfusion.refiner_blocks.0.attn.wq.weight": ("BF16", [4, 4]),
    }
    for index in range(KREA2_DEPTH):
        for name, shape in projections.items():
            key = f"{prefix}blocks.{index}.{name}"
            entries[f"{key}.weight"] = (dtype, shape)
            if dtype == "I8" and descriptor:
                entries[f"{key}.{DESCRIPTOR}"] = ("U8", [DESCRIPTOR_SIZE])
    return entries


def krea2_file(path, **options):
    return write_header_file(path, krea2_entries(**options))


H3_DIM, H3_INNER, H3_FFN, H3_DEPTH, H3_PATCH = 8, 12, 10, 3, 96


def minimax_h3_image_entries(dtype="I8", descriptor=True, prefix="", heads=6, video=False):
    entries = {
        f"{prefix}video_patch_proj.weight": ("F32", [H3_DIM, H3_PATCH]),
        f"{prefix}condition_proj.weight": ("BF16", [H3_DIM, 4]),
        f"{prefix}final_layer.video_out.weight": ("F32", [heads * H3_PATCH, H3_DIM]),
        f"{prefix}token_refiner.blocks.0.attn.qkv_proj.weight": ("BF16", [3 * H3_INNER, H3_DIM]),
    }
    if video:
        entries[f"{prefix}audio_patch_proj.weight"] = ("F32", [H3_DIM, 4])
    projections = {
        "attn.qkv_proj": [3 * H3_INNER, H3_DIM], "attn.out_proj": [H3_DIM, H3_INNER], "mlp.fc1": [2 * H3_FFN, H3_DIM], "mlp.fc2": [H3_DIM, H3_FFN],
    }
    for index in range(H3_DEPTH):
        for name, shape in projections.items():
            key = f"{prefix}blocks.{index}.{name}"
            entries[f"{key}.weight"] = (dtype, shape)
            if dtype == "I8" and descriptor:
                entries[f"{key}.{DESCRIPTOR}"] = ("U8", [DESCRIPTOR_SIZE])
    return entries


def minimax_h3_image_file(path, **options):
    return write_header_file(path, minimax_h3_image_entries(**options))


IDEOGRAM_DIM, IDEOGRAM_FFN, IDEOGRAM_DEPTH = 8, 12, 3


def ideogram_entries(dtype="BF16", descriptor=True, prefix="", older=False, split=False):
    dim, ffn = IDEOGRAM_DIM, IDEOGRAM_FFN
    attention = {f"attention.{name}": [dim, dim] for name in ("to_q", "to_k", "to_v")} if split else {"attention.qkv": [3 * dim, dim]}
    projections = {
        **attention, "attention.o": [dim, dim], "feed_forward.w1": [ffn, dim], "feed_forward.w2": [dim, ffn], "feed_forward.w3": [ffn, dim],
    }
    entries = {
        f"{prefix}embed_image_indicator.weight": ("BF16", [2, dim]),
        f"{prefix}llm_cond_proj.weight": ("BF16", [dim, 52]),
        **({} if older else {f"{prefix}ref_latent_proj.weight": ("BF16", [dim, 512])}),
    }
    for index in range(IDEOGRAM_DEPTH):
        entries[f"{prefix}layers.{index}.adaln_modulation.weight"] = ("BF16", [4 * dim, 4])
        for name, shape in projections.items():
            key = f"{prefix}layers.{index}.{name}"
            entries[f"{key}.weight"] = (dtype, shape)
            if dtype == "I8" and descriptor:
                entries[f"{key}.{DESCRIPTOR}"] = ("U8", [DESCRIPTOR_SIZE])
    return entries


def ideogram_file(path, **options):
    return write_header_file(path, ideogram_entries(**options))


SDXL_DIM, SDXL_CONTEXT, SDXL_FFN = 8, 2048, 16
SDXL_DEPTHS = {
    "input_blocks.4.1": 2, "input_blocks.5.1": 2, "input_blocks.7.1": 10, "input_blocks.8.1": 10, "middle_block.1": 10,
    "output_blocks.0.1": 10, "output_blocks.1.1": 10, "output_blocks.2.1": 10,
    "output_blocks.3.1": 2, "output_blocks.4.1": 2, "output_blocks.5.1": 2,
}
SDXL_BLOCK = {
    **{f"attn1.{name}": [SDXL_DIM, SDXL_DIM] for name in ("to_q", "to_k", "to_v", "to_out.0")},
    "attn2.to_q": [SDXL_DIM, SDXL_DIM], "attn2.to_k": [SDXL_DIM, SDXL_CONTEXT], "attn2.to_v": [SDXL_DIM, SDXL_CONTEXT],
    "attn2.to_out.0": [SDXL_DIM, SDXL_DIM], "ff.net.0.proj": [2 * SDXL_FFN, SDXL_DIM], "ff.net.2": [SDXL_DIM, SDXL_FFN],
}


def sdxl_entries(dtype="F16", channels=4, sizes=2816):
    unet = {"input_blocks.0.0.weight": [320, channels, 3, 3], "label_emb.0.0.weight": [1280, sizes]}
    for stage, depth in SDXL_DEPTHS.items():
        unet |= {f"{stage}.{end}.weight": [SDXL_DIM, SDXL_DIM] for end in ("proj_in", "proj_out")}
        unet |= {f"{stage}.transformer_blocks.{index}.{name}.weight": shape for index in range(depth) for name, shape in SDXL_BLOCK.items()}
    others = {
        "first_stage_model.decoder.conv_in.weight": [8, 4, 3, 3],
        "conditioner.embedders.0.transformer.text_model.embeddings.token_embedding.weight": [16, 768],
        "conditioner.embedders.1.model.token_embedding.weight": [16, 1280],
    }
    return {key: (dtype, shape) for key, shape in {**{f"model.diffusion_model.{key}": shape for key, shape in unet.items()}, **others}.items()}


def sdxl_file(path, **options):
    return write_header_file(path, sdxl_entries(**options))
