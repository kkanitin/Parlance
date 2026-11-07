"""Opt-in smoke test against a real local LLM server (Ollama, vLLM, LM Studio).

Not run by default or in CI. Start a server, pull a model, then:

    PARLANCE_SMOKE_LOCAL_MODEL=ollama_chat/qwen3:8b \\
    PARLANCE_SMOKE_LOCAL_API_BASE=http://localhost:11434 \\
    uv run pytest -m local_llm

It checks that each LLM mode returns Thai text through the real endpoint; it
does not judge quality (use `parlance eval` for that).
"""

import os
from pathlib import Path

import pytest

from parlance.config import Settings
from parlance.models import Mode, TranslationRequest
from parlance.pipeline.factory import build_pipeline

ROOT = Path(__file__).resolve().parents[2]
MODEL = os.environ.get("PARLANCE_SMOKE_LOCAL_MODEL")
API_BASE = os.environ.get("PARLANCE_SMOKE_LOCAL_API_BASE")

pytestmark = [
    pytest.mark.local_llm,
    pytest.mark.skipif(not MODEL, reason="set PARLANCE_SMOKE_LOCAL_MODEL to run"),
]


@pytest.mark.parametrize("mode", [Mode.PLAIN, Mode.GLOSSARY, Mode.FULL])
def test_local_model_translates_in_each_llm_mode(mode: Mode) -> None:
    settings = Settings.model_validate(
        {
            "llm_model": MODEL,
            "llm_api_base": API_BASE,
            "llm_timeout_seconds": 300,
            "llm_num_retries": 0,
            "embedder": "hashing",
        }
    )
    pipeline = build_pipeline(
        settings,
        glossary_csv=ROOT / "data" / "glossary.csv",
        memory_file=ROOT / "data" / "translation_memory.csv",
    )
    result = pipeline.translate(
        TranslationRequest(
            text="The insurer shall indemnify the insured for loss caused by fire.",
            source_lang="en",
            target_lang="th",
            mode=mode,
        )
    )
    assert any("฀" <= ch <= "๿" for ch in result.text), result.text
    print(f"{mode.value}: {result.latency_ms} ms, warnings={result.warnings}\n{result.text}")
