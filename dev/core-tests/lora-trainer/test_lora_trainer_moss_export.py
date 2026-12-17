from src.platform.runtime.native.lora.key_mapping import map_lora_keys
from test_lora_trainer_moss_contract import adapter, inject_everywhere  # noqa: F401
from test_lora_trainer_support import DEPTH, engine, tiny_moss  # noqa: F401

PROJECTIONS = ("qkv", "o", "ffn_up_gate", "ffn_down")


def test_the_core_loader_maps_every_exported_key_onto_the_twelve_linear_weights(adapter):
    state = inject_everywhere(adapter, tiny_moss(), 4, 2.0).state_dict()
    mapped, unmatched = map_lora_keys(state, tiny_moss())
    assert unmatched == []
    assert set(mapped) == {f"layers.{index}.proj.{name}.weight" for index in range(DEPTH) for name in PROJECTIONS}
    assert sum(len(deltas) for deltas in mapped.values()) == 18
