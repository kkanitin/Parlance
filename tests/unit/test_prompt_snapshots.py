"""Golden prompts for insurance requests (PAR-106).

Register wording became domain-aware in PAR-106; insurance must keep exactly the
prompt it had before, so insurance eval scores stay comparable across that change.
The files under ``tests/fixtures/prompts/`` were written by the code before PAR-106.

Regenerate only when an insurance prompt change is intended (and say so in the
commit): ``PARLANCE_UPDATE_PROMPT_SNAPSHOTS=1 uv run pytest tests/unit/test_prompt_snapshots.py``.
"""

import os
from pathlib import Path

import pytest

from parlance.glossary.importer import read_glossary_csv, reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import Mode, TranslationRequest
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import TranslationPipeline
from parlance.translation_memory.embedder import HashingEmbedder
from parlance.translation_memory.importer import read_memory_file, reverse_entries
from parlance.translation_memory.repository import InMemoryTranslationMemoryRepository

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOTS = ROOT / "tests" / "fixtures" / "prompts"
UPDATE = os.environ.get("PARLANCE_UPDATE_PROMPT_SNAPSHOTS") == "1"

TEXT = {
    "en": "The insured must pay the premium before the policy lapses. The deductible applies.",
    "th": "ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัย",
}
PAIRS = [("en", "th"), ("th", "en"), ("en", "ja"), ("en", "vi")]
# `full-minus-domain` is where the register wording and the domain section part ways.
VARIANTS: dict[str, dict[str, object]] = {
    "plain": {"mode": Mode.PLAIN},
    "full": {"mode": Mode.FULL},
    "full-minus-domain": {"features": ["glossary", "register", "context", "memory"]},
}


def _pipeline() -> TranslationPipeline:
    terms = read_glossary_csv(ROOT / "data" / "glossary.csv")
    entries = read_memory_file(ROOT / "data" / "translation_memory.csv")
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository(terms + reverse_terms(terms)),
        memory=InMemoryTranslationMemoryRepository(
            HashingEmbedder(), entries + reverse_entries(entries)
        ),
        prompt_builder=PromptBuilder(ROOT / "src" / "parlance" / "prompts"),
    )


@pytest.mark.parametrize("variant", sorted(VARIANTS))
@pytest.mark.parametrize(("source", "target"), PAIRS)
def test_insurance_prompt_matches_snapshot(source: str, target: str, variant: str) -> None:
    request = TranslationRequest(
        text=TEXT[source],
        source_lang=source,
        target_lang=target,
        domain="insurance",
        context_before="Policy schedule, section 2.",
        **VARIANTS[variant],
    )
    prompt = _pipeline().prepare(request).prompt
    assert prompt is not None
    text = f"=== system ===\n{prompt.system}\n=== user ===\n{prompt.user}\n"
    path = SNAPSHOTS / f"insurance-{source}-{target}-{variant}.txt"
    if UPDATE:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    assert path.read_text(encoding="utf-8") == text
