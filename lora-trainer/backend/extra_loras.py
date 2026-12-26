from . import weights
from .errors import Invalid

SPEED_LORA = "speed_lora"
TRAINING_LORA = "training_lora"
NOT_AVAILABLE = "training_lora_not_available"


def speed(profile):
    wanted = profile.get(SPEED_LORA)
    found = None if wanted is None else weights.speed_lora(wanted["sha256"])
    return found and {**found, "strength": wanted["strength"]}


def profiles(adapter) -> dict:
    return {name: profile for name, profile in adapter.sample_profiles.items() if SPEED_LORA not in profile or speed(profile)}


def missing_for_training(adapter):
    wanted = adapter.training_lora
    if wanted is None or weights.speed_lora(wanted["sha256"]):
        return None
    return f"{adapter.label} trains only with the training LoRA {wanted['file']}. Add this file to the LoRAs of the server, then come back."


def training(adapter):
    wanted = adapter.training_lora
    if wanted is None:
        return None
    refusal = missing_for_training(adapter)
    if refusal is not None:
        raise Invalid(NOT_AVAILABLE, refusal)
    return {**weights.speed_lora(wanted["sha256"]), "strength": wanted["strength"]}
