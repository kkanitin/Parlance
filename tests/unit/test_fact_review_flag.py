"""Fact mismatches flag a segment as needing a human (PAR-160)."""

from pathlib import Path

from parlance.cli import _review_lines
from parlance.eval.flagging import SIGNALS_AND_QUALITY, flagging_rows
from parlance.eval.runner import ItemResult
from parlance.fact_check import check_facts
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import (
    FactReport,
    SegmentSignals,
    TermReport,
    TranslationRequest,
    TranslationResult,
)
from parlance.pipeline.runner import TranslationPipeline
from parlance.profiles import get_profile
from parlance.prompt_template import PromptBuilder
from parlance.quality.confidence import assess
from parlance.quality.llm_judge import LLMJudgeEstimator
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from tests.fakes import FakeChatModel, FakeJudgeChatModel

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"
EN, TH = get_profile("en"), get_profile("th")


def _facts(source: str, target: str) -> FactReport:
    return check_facts(source, target, EN, TH)


def _signal(source: str, translation: str, **fields: object) -> SegmentSignals:
    return SegmentSignals(
        index=0,
        source=source,
        translation=translation,
        terms=TermReport(),
        facts=_facts(source, translation),
        quality_score=0.95,
        **fields,
    )


# --- the hard rule ---------------------------------------------------------------------


def test_a_wrong_amount_is_flagged_with_a_readable_reason() -> None:
    signal = _signal("A fine of 100,000 baht.", "ปรับ 10,000 บาท")
    decision = assess(signal)
    assert (decision.needs_review, decision.confidence) == (True, 0.0)
    assert decision.reasons == [
        "100,000 baht is in the source but not in the translation",
        "10,000 บาท is in the translation but not in the source",
    ]


def test_correct_facts_are_not_flagged() -> None:
    signal = _signal("Section 1 of the Life Insurance Act, B.E. 2535 (1992)", "มาตรา ๑ พ.ศ. ๒๕๓๕")
    assert signal.facts is not None
    assert signal.facts.ok
    assert assess(signal).needs_review is False


def test_a_missing_fact_counts_only_if_the_whole_output_misses_it() -> None:
    signal = _signal("Pay 500 baht within 30 days.", "ชำระภายใน 30 วัน")
    whole_output_has_it = _facts("Pay 500 baht within 30 days. Thanks.", "ชำระภายใน 30 วัน 500 บาท")
    whole_output_lacks_it = _facts("Pay 500 baht within 30 days. Thanks.", "ชำระภายใน 30 วัน")
    assert assess(signal, document_facts=whole_output_has_it).needs_review is False
    assert assess(signal, document_facts=whole_output_lacks_it).reasons == [
        "500 baht is in the source but not in the translation"
    ]


def test_a_year_left_in_the_common_era_flags_whatever_the_document_says() -> None:
    signal = _signal("on 14 April 1967", "เมื่อวันที่ 14 เมษายน 1967")
    document = _facts("on 14 April 1967", "เมื่อวันที่ 14 เมษายน 2510")  # no calendar issue
    reasons = assess(signal, document_facts=document).reasons
    assert len(reasons) == 1
    assert reasons[0].startswith("14 เมษายน 1967: year 1967 is in the Common Era")


# --- stored results written before PAR-160 ---------------------------------------------

STORED_SIGNAL = {
    "index": 0,
    "source": "A fine of 100,000 baht.",
    "translation": "ปรับ 10,000 บาท",
    "terms": {"hit": [], "missed": [], "forbidden_used": []},
    "memory_best_score": None,
    "memory_matches": None,
    "warnings": [],
    "quality_score": 0.9,
    "quality_reason": None,
    "confidence": 0.9,
    "needs_review": False,
    "reasons": [],
}


def test_stored_signals_without_facts_are_re_decided_unchanged() -> None:
    signal = SegmentSignals.model_validate(STORED_SIGNAL)
    assert signal.facts is None
    decision = assess(signal, document_facts=None)
    assert (decision.confidence, decision.needs_review, decision.reasons) == (0.9, False, [])


def test_stored_results_without_facts_still_load_and_flag_as_before() -> None:
    stored: dict[str, object] = {
        "text": "ปรับ 10,000 บาท",
        "mode": "glossary",
        "lang_pair": "en->th",
        "domain": "insurance",
        "register": None,
        "model": "fake",
        "prompt_version": None,
        "latency_ms": 1,
        "usage": {"input_tokens": 1, "output_tokens": 1},
        "segments": 1,
        "terms": {"hit": [], "missed": [], "forbidden_used": []},
        "segment_signals": [STORED_SIGNAL],
    }
    result = TranslationResult.model_validate(stored)
    assert result.facts is None
    assert result.segment_signals[0].facts is None


# --- in the pipeline -------------------------------------------------------------------


def _translate(replies: dict[str, str], text: str) -> TranslationResult:
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository([]),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=FakeChatModel(reply=lambda segment: replies.get(segment, segment)),
        quality_estimator=LLMJudgeEstimator(FakeJudgeChatModel(lambda _s, _t: 95), PROMPTS_DIR),
    )
    return pipeline.translate(TranslationRequest(text=text, source_lang="en", target_lang="th"))


def test_pipeline_flags_a_seeded_mismatch_and_passes_correct_output() -> None:
    text = "The fine is 100,000 baht. Thank you."
    wrong = _translate(
        {"The fine is 100,000 baht.": "ค่าปรับ 10,000 บาท", "Thank you.": "ขอบคุณ"}, text
    )
    fine, thanks = wrong.segment_signals
    assert fine.needs_review is True
    assert "100,000 baht is in the source but not in the translation" in fine.reasons
    assert thanks.needs_review is False
    assert wrong.facts is not None
    assert not wrong.facts.ok
    assert "segment 1 (0.00): 100,000 baht is in the source but not in the translation; " in (
        "\n".join(_review_lines(wrong))
    )

    right = _translate(
        {"The fine is 100,000 baht.": "ค่าปรับ 100,000 บาท", "Thank you.": "ขอบคุณ"}, text
    )
    assert right.facts is not None
    assert right.facts.ok
    assert [s.needs_review for s in right.segment_signals] == [False, False]


def test_a_number_moved_to_the_next_segment_is_not_flagged() -> None:
    replies = {"Pay 500 baht.": "ชำระเงิน", "Thank you.": "500 บาท ขอบคุณ"}
    result = _translate(replies, "Pay 500 baht. Thank you.")
    first, second = result.segment_signals
    assert first.facts is not None
    assert not first.facts.ok  # the segment alone misses it
    assert [first.needs_review, second.needs_review] == [False, False]


def _stored(item_id: str, result: TranslationResult) -> ItemResult:
    return ItemResult(
        item_id=item_id,
        mode="full",
        pair="en->th",
        doc_id="d",
        origin="public",
        source="Pay 500 baht. Thank you.",
        reference=result.text,  # chrF 100: only the fact rule can flag it
        hypothesis=result.text,
        expected_terms=TermReport(),
        result=result,
    )


def test_flagging_eval_re_decides_with_the_document_facts() -> None:
    text = "Pay 500 baht. Thank you."
    moved = _translate({"Pay 500 baht.": "ชำระเงิน", "Thank you.": "500 บาท ขอบคุณ"}, text)
    dropped = _translate({"Pay 500 baht.": "ชำระเงิน", "Thank you.": "ขอบคุณ"}, text)
    stored = [
        _stored("moved", moved),
        _stored("dropped", dropped),
        # As written before PAR-160: no fact check anywhere, so nothing flags it.
        _stored(
            "old",
            dropped.model_copy(
                update={
                    "facts": None,
                    "segment_signals": [
                        s.model_copy(update={"facts": None}) for s in dropped.segment_signals
                    ],
                }
            ),
        ),
    ]
    [row] = [r for r in flagging_rows(stored, [0.7]) if r.config == SIGNALS_AND_QUALITY]
    assert (row.items, row.flagged) == (3, 1)
