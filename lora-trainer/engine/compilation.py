import importlib.util
import os
import shutil
import sysconfig
from pathlib import Path

from .hardware import CUDA

TRITON = "triton"
C_COMPILERS = ("clang", "gcc")
PYTHON_HEADER = "Python.h"
INCLUDE_VARIABLES = ("CPATH", "C_INCLUDE_PATH")
NOT_ON_CARD = "the run is not on a graphics card"
NO_TRITON = "Triton is not installed"
NO_C_COMPILER = "no C compiler is installed"
NO_PYTHON_HEADERS = "the Python headers are not installed"
COMPILE_SKIPPED = "the blocks are not compiled: {reason}; the run goes on without compilation"
COMPILE_FAILED = "the compiled blocks failed at the first step ({error}); the run goes on without compilation"


def missing_for_compilation(device):
    if device.type != CUDA:
        return NOT_ON_CARD
    if importlib.util.find_spec(TRITON) is None:
        return NO_TRITON
    if not os.environ.get("CC") and not any(shutil.which(name) for name in C_COMPILERS):
        return NO_C_COMPILER
    if not any((Path(folder) / PYTHON_HEADER).is_file() for folder in _include_folders()):
        return NO_PYTHON_HEADERS
    return None


def _include_folders():
    folders = [sysconfig.get_paths()["include"]]
    for name in INCLUDE_VARIABLES:
        folders += [folder for folder in os.environ.get(name, "").split(os.pathsep) if folder]
    return folders
