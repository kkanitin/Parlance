"""Importing the CLI and the API loads no heavy optional library (PAR-228, ADR 0015).

The heavy extras (torch, Docling, COMET, FlagEmbedding, faster-whisper, RapidOCR, pywebview,
Langfuse) are imported inside the functions that need them, never at module level, so the
core install starts fast and stays torch-free. import-linter cannot tell a lazy import from a
module-level one, so this test imports the entry points in a fresh interpreter and looks at
what ended up in `sys.modules`. A missing extra is no excuse: the test checks names, so it
also holds where the extra is installed.
"""

import json
import subprocess
import sys

import pytest

# Top-level import names, not distribution names (pywebview is `webview`).
HEAVY_MODULES = (
    "torch",
    "transformers",
    "docling",
    "comet",
    "FlagEmbedding",
    "faster_whisper",
    "ctranslate2",
    "rapidocr",
    "onnxruntime",
    "webview",
    "langfuse",
)

ENTRY_POINTS = ("parlance.cli", "parlance.api.app")


def loaded_heavy_modules(module: str) -> list[str]:
    code = (
        "import importlib, json, sys\n"
        f"importlib.import_module({module!r})\n"
        f"heavy = {HEAVY_MODULES!r}\n"
        "print(json.dumps(sorted(m for m in sys.modules if m.split('.')[0] in heavy)))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=120
    )
    loaded: list[str] = json.loads(result.stdout.strip().splitlines()[-1])
    return loaded


@pytest.mark.parametrize("module", ENTRY_POINTS)
def test_entry_point_imports_no_heavy_library(module: str) -> None:
    loaded = loaded_heavy_modules(module)
    assert not loaded, (
        f"importing {module} loads {loaded}: import the heavy library inside the function "
        "that uses it (agent/docs/conventions.md, torch-free core)"
    )
