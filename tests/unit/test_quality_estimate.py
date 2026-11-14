"""Reference-free quality estimate per segment (PAR-65): LLM judge, off by default."""

from pathlib import Path

import pytest

from parlance.config import Settings
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, Mode, TranslationRequest
from parlance.pipeline.factory import build_pipeline
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import (
    NUMBERING_WARNING,
    QUALITY_ESTIMATE_FAILED_WARNING,
    TranslationPipeline,
)
from parlance.profiles import get_profile
from parlance.quality.llm_judge import (
    MISSING_JUDGEMENT_WARNING,
    LLMJudgeEstimator,
    format_pairs,
    parse_judgements,
)
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from parlance.translators.base import ChatCompletion
from tests.fakes import FakeChatModel, FakeJudgeChatModel

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"
EN, TH = get_profile("en"), get_profile("th")
TEXT = "Read your policy. Pay the premium."
EMPTY_GLOSSARY = (
    "term_id,source_lang,target_lang,source_locale,target_locale,domain,"
    "source_term,target_term,forbidden_variants,notes\n"
)


def _pipeline(
    terms: list[GlossaryTerm],
    judge: FakeJudgeChatModel | None = None,
    chat: FakeChatModel | None = None,
) -> TranslationPipeline:
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository(terms + reverse_terms(terms)),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=chat or FakeChatModel(),
        quality_estimator=None if judge is None else LLMJudgeEstimator(judge, PROMPTS_DIR),
    )


def _request() -> TranslationRequest:
    return TranslationRequest(text=TEXT, source_lang="en", target_lang="th", mode=Mode.GLOSSARY)


def test_parse_judgements_reads_scores_and_reasons() -> None:
    first, second, third = parse_judgements("[1] 92 | ok\n[2] 45|wrong number\n[3] 70", 3)
    assert first is not None
    assert (first.score, first.reason) == (0.92, "ok")
    assert second is not None
    assert (second.score, second.reason) == (0.45, "wrong number")
    assert third is not None
    assert (third.score, third.reason) == (0.70, "")


def test_parse_judgements_never_guesses() -> None:
    output = "Here you go:\n[1] 150 | too high\n[3] 80 | out of range\n[2] eighty"
    assert parse_judgements(output, 2) == [None, None]
    first, second = parse_judgements("[1] 80 | a\n[1] 10 | repeated\n[2] 0 | b", 2)
    assert first is not None
    assert first.score == 0.8
    assert second is not None
    assert second.score == 0.0


def test_format_pairs_numbers_and_flattens() -> None:
    assert format_pairs([("a\nb", "x"), ("c", "y  z")]) == (
        "[1] SOURCE: a b\n    TRANSLATION: x\n[2] SOURCE: c\n    TRANSLATION: y z"
    )


def test_judge_scores_each_pair_in_one_call() -> None:
    judge = FakeJudgeChatModel(lambda source, _t: 40 if "premium" in source else 95)
    estimate = LLMJudgeEstimator(judge, PROMPTS_DIR).estimate(
        [("Read your policy.", "x"), ("Pay the premium.", "y")], EN, TH, "en-GB", "th-TH"
    )
    assert [q.score if q else None for q in estimate.scores] == [0.95, 0.40]
    assert len(judge.prompts) == 1
    system, user = judge.prompts[0]
    assert "from English to Thai" in system
    assert "English (en-GB) to Thai (th-TH)" in user
    assert estimate.template_id is not None
    assert estimate.template_id.startswith("judge.v1@")
    assert estimate.usage.cost_usd == 0.0002
    assert estimate.warnings == []


def test_missing_judgements_are_counted() -> None:
    class Partial(FakeJudgeChatModel):
        def complete(self, system: str, user: str) -> ChatCompletion:
            done = super().complete(system, user)
            return done.model_copy(update={"text": done.text.splitlines()[0]})

    estimate = LLMJudgeEstimator(Partial(), PROMPTS_DIR).estimate(
        [("a", "b"), ("c", "d")], EN, TH, "en-GB", "th-TH"
    )
    assert estimate.scores[1] is None
    assert estimate.warnings == [MISSING_JUDGEMENT_WARNING.format(count=1)]


def test_no_pairs_no_call() -> None:
    judge = FakeJudgeChatModel()
    estimate = LLMJudgeEstimator(judge, PROMPTS_DIR).estimate([], EN, TH, "en-GB", "th-TH")
    assert estimate.scores == []
    assert estimate.usage.cost_usd is None
    assert judge.prompts == []


def test_off_by_default_makes_no_call_and_changes_nothing(
    glossary_terms: list[GlossaryTerm],
) -> None:
    result = _pipeline(glossary_terms).translate(_request())
    assert result.quality_usage is None
    assert result.quality_estimator is None
    assert result.usage.cost_usd == 0.001  # the translation call only
    assert all(s.quality_score is None for s in result.segment_signals)


def test_on_scores_every_segment_and_adds_its_cost(glossary_terms: list[GlossaryTerm]) -> None:
    judge = FakeJudgeChatModel(lambda source, _t: 30 if "premium" in source else 90)
    result = _pipeline(glossary_terms, judge).translate(_request())
    first, second = result.segment_signals
    assert (first.quality_score, first.quality_reason) == (0.9, "fake reason 1")
    assert (second.quality_score, second.quality_reason) == (0.3, "fake reason 2")
    assert result.quality_usage is not None
    assert result.quality_usage.cost_usd == 0.0002
    assert result.usage.cost_usd == pytest.approx(0.0012)  # translation + judge
    assert result.quality_estimator is not None
    assert result.quality_estimator.startswith("llm-judge:fake/judge judge.v1@")
    # The judge sees each segment's own translation (FakeChatModel upper-cases).
    assert "TRANSLATION: READ YOUR POLICY." in judge.prompts[0][1]


def test_lost_numbering_sends_nothing_to_judge(glossary_terms: list[GlossaryTerm]) -> None:
    judge = FakeJudgeChatModel()
    chat = FakeChatModel(keep_numbers=False)
    result = _pipeline(glossary_terms, judge, chat).translate(_request())
    assert NUMBERING_WARNING in result.warnings
    assert judge.prompts == []
    assert all(s.quality_score is None for s in result.segment_signals)


def test_failing_judge_keeps_the_translation(glossary_terms: list[GlossaryTerm]) -> None:
    class Broken(FakeJudgeChatModel):
        def complete(self, system: str, user: str) -> ChatCompletion:
            raise TimeoutError("judge timed out")

    result = _pipeline(glossary_terms, Broken()).translate(_request())
    assert result.text
    assert QUALITY_ESTIMATE_FAILED_WARNING.format(error="TimeoutError") in result.warnings
    assert all(s.quality_score is None for s in result.segment_signals)
    assert result.usage.cost_usd == 0.001


def test_factory_builds_the_judge_only_when_asked(tmp_path: Path) -> None:
    glossary = tmp_path / "glossary.csv"
    glossary.write_text(EMPTY_GLOSSARY, encoding="utf-8")
    settings = Settings(_env_file=None, llm_model="a/b")
    assert build_pipeline(settings, glossary)._quality is None
    on = build_pipeline(settings, glossary, quality_estimate=True)._quality
    assert on is not None
    assert on.name == "llm-judge:a/b"
    judged = Settings(
        _env_file=None,
        llm_model="a/b",
        quality_estimate=True,
        judge_model="c/d",
    )
    estimator = build_pipeline(judged, glossary)._quality
    assert estimator is not None
    assert estimator.name == "llm-judge:c/d"
    assert build_pipeline(judged, glossary, quality_estimate=False)._quality is None
