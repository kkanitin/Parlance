"""Confidence score and needs-review flag (PAR-66): hard rules and the threshold."""

from pathlib import Path

import pytest

from parlance.cli import _review_lines
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, Mode, SegmentSignals, TermReport, TranslationRequest
from parlance.pipeline.output_check import MARKDOWN_OUTPUT_WARNING, OVERLONG_OUTPUT_WARNING
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import NUMBERING_WARNING, TranslationPipeline
from parlance.quality.confidence import (
    DEFAULT_REVIEW_THRESHOLD,
    NO_SIGNAL_CONFIDENCE,
    NO_SIGNAL_REASON,
    assess,
)
from parlance.quality.llm_judge import LLMJudgeEstimator
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from tests.fakes import FakeChatModel, FakeJudgeChatModel

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"


def _signal(**fields: object) -> SegmentSignals:
    base: dict[str, object] = {"index": 0, "source": "s", "translation": "t", "terms": TermReport()}
    return SegmentSignals.model_validate(base | fields)


# --- hard rules -------------------------------------------------------------


@pytest.mark.parametrize(
    ("signal", "warnings", "reasons"),
    [
        (_signal(terms=TermReport(missed=["ins-001"])), [], ["missed term ins-001"]),
        (
            _signal(terms=TermReport(hit=["ins-005"], forbidden_used=["ins-005"])),
            [],
            ["forbidden variant for ins-005"],
        ),
        (
            _signal(translation=None, terms=None, warnings=[NUMBERING_WARNING]),
            [NUMBERING_WARNING],
            [NUMBERING_WARNING],
        ),
        (_signal(), [OVERLONG_OUTPUT_WARNING], [OVERLONG_OUTPUT_WARNING]),
        (_signal(), [MARKDOWN_OUTPUT_WARNING], [MARKDOWN_OUTPUT_WARNING]),
    ],
)
def test_hard_rules_always_flag(
    signal: SegmentSignals, warnings: list[str], reasons: list[str]
) -> None:
    # Even a perfect quality estimate and memory match cannot clear a hard rule.
    strong = signal.model_copy(update={"quality_score": 1.0, "memory_best_score": 1.0})
    decision = assess(strong, warnings, threshold=0.0)
    assert decision.needs_review is True
    assert decision.confidence == 0.0
    assert decision.reasons == reasons


def test_every_hard_rule_is_listed() -> None:
    signal = _signal(
        terms=TermReport(missed=["ins-001", "ins-002"], forbidden_used=["ins-004"]),
        warnings=["transcription: repeated"],
    )
    assert assess(signal).reasons == [
        "missed term ins-001",
        "missed term ins-002",
        "forbidden variant for ins-004",
        "transcription: repeated",
    ]


def test_a_segment_miss_counts_only_if_the_document_misses_it_too() -> None:
    signal = _signal(terms=TermReport(missed=["ins-001", "ins-004"]), quality_score=0.9)
    decision = assess(signal, document_missed=["ins-001"])
    assert decision.reasons == ["missed term ins-001"]
    assert assess(signal, document_missed=[]).needs_review is False


def test_term_in_a_neighbouring_segment_is_not_flagged(
    glossary_terms: list[GlossaryTerm],
) -> None:
    # The model moved "policy" (กรมธรรม์) into the next segment's translation.
    replies = {"Read your policy.": "โปรดอ่าน", "Thank you.": "กรมธรรม์ ขอบคุณ"}
    chat = FakeChatModel(reply=lambda text: replies.get(text, text))
    judge = FakeJudgeChatModel(lambda _s, _t: 90)
    request = TranslationRequest(
        text="Read your policy. Thank you.", source_lang="en", target_lang="th"
    )
    result = _pipeline(glossary_terms, judge, chat).translate(request)
    first = result.segment_signals[0]
    assert first.terms is not None and first.terms.missed == ["ins-004"]  # the signal stays
    assert result.terms.hit == ["ins-004"]
    assert (first.needs_review, first.reasons) == (False, [])


def test_other_document_warnings_do_not_flag() -> None:
    assert assess(_signal(quality_score=0.9), ["quality estimate failed (X)"]).needs_review is False


# --- graded confidence and the threshold --------------------------------------


def test_no_signal_needs_review_at_the_default_threshold() -> None:
    decision = assess(_signal())
    assert decision.confidence == NO_SIGNAL_CONFIDENCE
    assert decision.needs_review is True
    assert decision.reasons == [NO_SIGNAL_REASON]
    assert assess(_signal(), threshold=NO_SIGNAL_CONFIDENCE).needs_review is False


def test_threshold_edges() -> None:
    at = _signal(quality_score=DEFAULT_REVIEW_THRESHOLD)
    assert assess(at).needs_review is False  # at the threshold is safe
    below = _signal(quality_score=0.69, quality_reason="omits a clause")
    decision = assess(below)
    assert decision.needs_review is True
    assert decision.reasons == ["low quality estimate 0.69: omits a clause"]
    assert assess(below, threshold=0.6).needs_review is False


def test_quality_estimate_alone() -> None:
    assert assess(_signal(quality_score=0.95)).confidence == 0.95
    assert assess(_signal(quality_score=0.3)).reasons == ["low quality estimate 0.30"]


def test_memory_alone_raises_confidence_but_its_absence_does_not_lower_it() -> None:
    assert assess(_signal(memory_best_score=0.92)).confidence == 0.92
    assert assess(_signal(memory_best_score=0.92)).needs_review is False
    assert assess(_signal(memory_best_score=0.0)).confidence == NO_SIGNAL_CONFIDENCE
    weak = assess(_signal(memory_best_score=0.6))
    assert (weak.confidence, weak.reasons) == (0.6, ["best memory match only 0.60"])
    # With a quality estimate, no memory match leaves the estimate as it is.
    assert assess(_signal(quality_score=0.8, memory_best_score=0.0)).confidence == 0.8
    assert assess(_signal(quality_score=0.4, memory_best_score=0.9)).confidence == 0.9


# --- in the pipeline and the CLI ------------------------------------------------


REPLIES = {"Read your policy.": "อ่านกรมธรรม์ของคุณ", "The insured signs.": "ผู้ลงนาม"}
TEXT = "Read your policy. The insured signs."


def _pipeline(
    terms: list[GlossaryTerm],
    judge: FakeJudgeChatModel | None = None,
    chat: FakeChatModel | None = None,
    review_threshold: float = DEFAULT_REVIEW_THRESHOLD,
) -> TranslationPipeline:
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository(terms + reverse_terms(terms)),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=chat or FakeChatModel(reply=lambda text: REPLIES.get(text, text)),
        quality_estimator=None if judge is None else LLMJudgeEstimator(judge, PROMPTS_DIR),
        review_threshold=review_threshold,
    )


def _request(**fields: object) -> TranslationRequest:
    return TranslationRequest(
        text=TEXT, source_lang="en", target_lang="th", mode=Mode.GLOSSARY, **fields
    )


def test_every_segment_gets_a_decision_and_the_document_a_count(
    glossary_terms: list[GlossaryTerm],
) -> None:
    judge = FakeJudgeChatModel(lambda _s, _t: 85)
    result = _pipeline(glossary_terms, judge).translate(_request())
    policy, insured = result.segment_signals
    assert (policy.confidence, policy.needs_review, policy.reasons) == (0.85, False, [])
    assert (insured.confidence, insured.needs_review) == (0.0, True)
    assert insured.reasons == ["missed term ins-001"]
    assert result.review is not None
    assert (result.review.flagged, result.review.total, result.review.threshold) == (1, 2, 0.7)


def test_request_threshold_overrides_the_default(glossary_terms: list[GlossaryTerm]) -> None:
    judge = FakeJudgeChatModel(lambda _s, _t: 85)
    pipeline = _pipeline(glossary_terms, judge, review_threshold=0.9)
    assert pipeline.translate(_request()).segment_signals[0].needs_review is True
    result = pipeline.translate(_request(review_threshold=0.5))
    assert result.segment_signals[0].needs_review is False
    assert result.review is not None and result.review.threshold == 0.5


def test_cli_prints_the_count_and_each_flagged_segment(
    glossary_terms: list[GlossaryTerm],
) -> None:
    result = _pipeline(glossary_terms).translate(_request())
    assert _review_lines(result) == [
        "review: 2 of 2 segments need a human (confidence below 0.70)",
        "segment 1 (0.50): no quality signal",
        "segment 2 (0.00): missed term ins-001",
    ]


def test_cli_does_not_repeat_document_warnings(glossary_terms: list[GlossaryTerm]) -> None:
    broken = _pipeline(glossary_terms, chat=FakeChatModel(keep_numbers=False)).translate(_request())
    assert NUMBERING_WARNING in broken.warnings
    assert _review_lines(broken) == ["review: 2 of 2 segments need a human (confidence below 0.70)"]
