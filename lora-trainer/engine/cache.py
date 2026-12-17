import hashlib
import json
import os
import tempfile
from pathlib import Path

from safetensors import safe_open
from safetensors.torch import save_file

from engine.protocol import replace_with_retry

SUFFIX = ".safetensors"
TEMPORARY_SUFFIX = ".tmp"
KEY_FIELD = "key"


def fingerprint(*parts):
    encoded = json.dumps(list(parts), separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


class TensorCache:
    def __init__(self, directory):
        self.directory = Path(directory)

    def path(self, key):
        return self.directory / f"{key}{SUFFIX}"

    def get(self, key):
        try:
            with safe_open(str(self.path(key)), framework="pt", device="cpu") as handle:
                if (handle.metadata() or {}).get(KEY_FIELD) != key:
                    return None
                return {name: handle.get_tensor(name) for name in handle.keys()}
        except Exception:
            return None

    def put(self, key, tensors):
        self.directory.mkdir(parents=True, exist_ok=True)
        contiguous = {name: tensor.detach().cpu().contiguous() for name, tensor in tensors.items()}
        descriptor, temporary = tempfile.mkstemp(dir=self.directory, prefix=key, suffix=TEMPORARY_SUFFIX)
        os.close(descriptor)
        try:
            save_file(contiguous, temporary, metadata={KEY_FIELD: key})
            replace_with_retry(temporary, self.path(key))
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
