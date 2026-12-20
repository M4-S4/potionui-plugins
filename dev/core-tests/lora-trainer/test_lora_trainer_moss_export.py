from src.platform.runtime.native.lora.key_mapping import map_lora_keys
from test_lora_trainer_moss_contract import adapter, inject_everywhere  # noqa: F401
from test_lora_trainer_support import DEPTH, PUBLISHED_DEPTH, engine, published_size_moss, tiny_moss  # noqa: F401

PROJECTIONS = ("qkv", "o", "ffn_up_gate", "ffn_down")


def test_the_core_loader_maps_every_exported_key_onto_the_twelve_linear_weights(adapter):
    state = inject_everywhere(adapter, tiny_moss(), 4, 2.0).state_dict()
    mapped, unmatched = map_lora_keys(state, tiny_moss())
    assert unmatched == []
    assert set(mapped) == {f"layers.{index}.proj.{name}.weight" for index in range(DEPTH) for name in PROJECTIONS}
    assert sum(len(deltas) for deltas in mapped.values()) == 18


def test_the_core_loader_maps_every_exported_key_of_a_model_of_the_published_size(adapter):
    model = published_size_moss()
    injection = inject_everywhere(adapter, model, 1, 1.0)
    state = injection.state_dict()
    injection.remove()
    mapped, unmatched = map_lora_keys(state, model)
    assert unmatched == []
    assert set(mapped) == {f"layers.{index}.proj.{name}.weight" for index in range(PUBLISHED_DEPTH) for name in PROJECTIONS}
    assert sum(len(deltas) for deltas in mapped.values()) == 6 * PUBLISHED_DEPTH
    assert {tuple(state[f"lora_unet_layers_41_proj_{name}.lora_up.weight"].shape) for name in ("q", "ffn_up_gate")} == {(3072, 1), (16384, 1)}
