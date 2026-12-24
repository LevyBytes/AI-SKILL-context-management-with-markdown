"""Load a script to test, and give its test a folder of its own.

A test file runs on its own, python scripts/tests/test_<script>.py, or with the others through scripts/testing/self_tests.py. It
writes only in the folder that the temp variable of the environment names, never in the skill, and does not run without one.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
from pathlib import Path
from types import ModuleType
from typing import Callable

sys.dont_write_bytecode = True   # keep the skill folder free of __pycache__
SCRIPTS = Path(__file__).resolve().parent.parent


def load(relative: str) -> ModuleType:
    """The script as a module, loaded once: its path is relative to scripts/, and its folder is searched for what it imports."""
    path = SCRIPTS / relative
    name = path.stem.replace("-", "_")
    loaded = sys.modules.get(name)
    if loaded is not None and Path(getattr(loaded, "__file__", None) or "").resolve() == path:
        return loaded
    sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"{path} is missing")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def main(test: Callable[[Path], int]) -> int:
    """Run a test with a new folder in the temp folder, removed afterwards; its exit code, or 2 when it did not run."""
    runner = load("testing/self_tests.py")
    if sys.version_info < (3, 12):
        print(f"REFUSED  Python 3.12+ required; running {sys.version.split()[0]}")
        return 2
    try:
        temp = runner.temp_folder(SCRIPTS.parent)
    except runner.NoTempFolder as reason:
        print(f"WARNING  {reason}")
        return 2
    # Another program can hold a sample file open for a moment, which says nothing about the script.
    with tempfile.TemporaryDirectory(prefix="test-", dir=temp, ignore_cleanup_errors=True) as folder:
        return test(Path(os.path.realpath(folder)) / "work")
