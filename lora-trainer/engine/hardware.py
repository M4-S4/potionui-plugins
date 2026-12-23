import gc

import torch

from .config import ALL_BLOCKS
from .errors import EngineError

CUDA = "cuda"
CPU = "cpu"
MEBIBYTE = 2**20


def available():
    return torch.device(CUDA if torch.cuda.is_available() else CPU)


def free_mib(device):
    return torch.cuda.mem_get_info(device)[0] / MEBIBYTE


def card_name(device):
    return torch.cuda.get_device_name(device) if device.type == CUDA else None


def text_encoder_device(config, device):
    preset = config.memory_preset
    if not preset.text_encoder_on_cpu:
        return device
    wanted = preset.text_encoder_gpu_min_free_mib
    if wanted is not None and device.type == CUDA and free_mib(device) >= wanted:
        return device
    return torch.device(CPU)


def decode_device(config, device):
    return torch.device(CPU) if config.memory_preset.decode_on_cpu else device


def memory_peaks(device):
    if device.type != CUDA:
        return None, None
    return torch.cuda.max_memory_allocated() / MEBIBYTE, torch.cuda.max_memory_reserved() / MEBIBYTE


def memory_reading(device):
    if device.type != CUDA:
        return None
    free, total = torch.cuda.mem_get_info(device)
    return {
        "allocated_mb": torch.cuda.memory_allocated(device) / MEBIBYTE,
        "reserved_mb": torch.cuda.memory_reserved(device) / MEBIBYTE,
        "peak_allocated_mb": torch.cuda.max_memory_allocated(device) / MEBIBYTE,
        "peak_reserved_mb": torch.cuda.max_memory_reserved(device) / MEBIBYTE,
        "free_mb": free / MEBIBYTE,
        "total_mb": total / MEBIBYTE,
    }


def reset_peaks(device):
    if device.type == CUDA:
        torch.cuda.reset_peak_memory_stats(device)


def empty_cache(device):
    if device.type == CUDA:
        torch.cuda.empty_cache()


def release(device):
    gc.collect()
    empty_cache(device)


def next_lever(config):
    if config.memory_preset.gradient_checkpointing != ALL_BLOCKS:
        return f"turn gradient checkpointing on (memory_preset.gradient_checkpointing: {ALL_BLOCKS})"
    if config.training.batch_size > 1:
        accumulation = config.training.batch_size * config.training.grad_accumulation
        return f"train with batch size 1 and gradient accumulation {accumulation}"
    return f"choose a bucket area smaller than {config.buckets.area} pixels"


def out_of_memory(config, exception):
    preset = config.memory_preset.id
    lever = next_lever(config)
    return EngineError(
        "out_of_memory",
        f"the device ran out of memory with the memory preset {preset}; next, {lever}",
        {"preset": preset, "lever": lever, "type": type(exception).__name__},
    )
