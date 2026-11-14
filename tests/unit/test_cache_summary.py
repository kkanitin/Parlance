"""Cached input tokens per variant in the eval summary (PAR-50)."""

from pathlib import Path

from parlance.eval.dataset import load_dataset
from parlance.eval.report import render_summary, summarize
from parlance.eval.runner import run_eval
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, Mode, Usage
from parlance.pipeline.modes import mode_variant
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import TranslationPipeline
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from parlance.translators.base import ChatCompletion
from tests.fakes import FakeChatModel

ROOT = Path(__file__).resolve().parents[2]
SMOKE = ROOT / "tests" / "fixtures" / "smoke.jsonl"


class _CachingFake(FakeChatModel):
    """Echoes like FakeChatModel; 1,000 input tokens, 600 read from and 100 written to cache."""

    def complete(self, system: str, user: str) -> ChatCompletion:
        completion = super().complete(system, user)
        usage = Usage(
            input_tokens=1000,
            output_tokens=50,
            cache_read_input_tokens=600,
            cache_creation_input_tokens=100,
            cost_usd=0.002,
            pricing="provider",
        )
        return completion.model_copy(update={"usage": usage})


def _pipeline(chat: FakeChatModel, glossary_terms: list[GlossaryTerm]) -> TranslationPipeline:
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository(glossary_terms),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(ROOT / "src" / "parlance" / "prompts"),
        chat_model=chat,
    )


MANIFEST = {
    "started_at": "2026-11-08T00:00:00+00:00",
    "dataset": "smoke.jsonl",
    "dataset_sha256": "0" * 64,
    "items": 2,
    "origins": ["synthetic"],
    "llm_model": "fake/echo",
    "llm_temperature": 0.0,
    "prompt_template": "translate.v1@x",
    "git_sha": "abc",
}


def test_summary_totals_and_shows_cached_input(glossary_terms: list[GlossaryTerm]) -> None:
    items = load_dataset(SMOKE)[:2]
    pipeline = _pipeline(_CachingFake(), glossary_terms)
    results = run_eval(items, [mode_variant(Mode.PLAIN)], pipeline.translate, glossary_terms)
    [row] = summarize(results)

    assert (row.input_tokens, row.cache_read_input_tokens) == (2000, 1200)
    assert row.cache_creation_input_tokens == 200
    assert row.cached_input_share == 0.6
    summary = render_summary([row], MANIFEST)
    assert "| Cached input |" in summary
    assert "| 60% |" in summary


def test_no_caching_shows_zero_share(glossary_terms: list[GlossaryTerm]) -> None:
    items = load_dataset(SMOKE)[:1]
    pipeline = _pipeline(FakeChatModel(), glossary_terms)
    results = run_eval(items, [mode_variant(Mode.PLAIN)], pipeline.translate, glossary_terms)
    [row] = summarize(results)
    assert row.cache_read_input_tokens == 0
    assert row.cached_input_share == 0.0
