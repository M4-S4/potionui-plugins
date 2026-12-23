import os
import subprocess
import sys

from .conftest import PLUGIN_ROOT

CORE_FREE = ("captions", "config", "errors", "protocol", "run_files")
TORCH_ONLY = (
    "checkpoint", "export", "lora", "memory", "noise", "optim", "families", "families.moss_image", "families.moss_image_io",
    "sampling", "loop", "data", "cache", "speed_lora", "training_lora", "hardware", "compilation", "journal", "progress", "caching",
    "conditions", "latents", "denoiser", "training", "drawing",
)


def run(modules, probe, folder):
    code = f"import sys; import {', '.join(f'engine.{name}' for name in modules)}; print({probe})"
    environment = {**os.environ, "PYTHONPATH": str(PLUGIN_ROOT)}
    done = subprocess.run([sys.executable, "-c", code], cwd=folder, env=environment, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]
    return done.stdout.strip().splitlines()[-1]


def test_the_engine_core_imports_away_from_the_host_application(tmp_path):
    assert run(CORE_FREE + TORCH_ONLY, "'src' in sys.modules", tmp_path) == "False"


def test_the_modules_the_plugin_shares_with_the_engine_do_not_load_torch(tmp_path):
    assert run(CORE_FREE, "'torch' in sys.modules", tmp_path) == "False"
