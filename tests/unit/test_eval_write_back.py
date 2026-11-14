"""Review write-back in evaluation (PAR-63): leakage guard and the write-back experiment."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from parlance.eval.dataset import EvalItem
from parlance.eval.runner import Translate, run_eval
from parlance.eval.writeback import (
    BASELINE_LABEL,
    WRITE_BACK_LABEL,
    reference_decisions,
    render_write_back_report,
    run_write_back_experiment,
    split_by_unit,
    unit_id,
)
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import Mode, ReviewDecision, TranslationRequest, TranslationResult
from parlance.pipeline.modes import mode_variant
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import TranslationPipeline
from parlance.translation_memory.embedder import HashingEmbedder
from parlance.translation_memory.repository import InMemoryTranslationMemoryRepository
from parlance.translation_memory.review import write_reviews
from tests.fakes import FakeChatModel

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 11, 8, tzinfo=UTC)

# Unit -> (English, Thai). s03 resembles s01 and s04 resembles s02, so writing back
# the first half should help the second half.
UNITS = {
    "doc-s01": (
        "The insurer shall pay the claim within fifteen days of receiving the documents.",
        "ผู้รับประกันภัยต้องจ่ายค่าสินไหมทดแทนภายในสิบห้าวันนับแต่วันที่ได้รับเอกสาร",
    ),
    "doc-s02": (
        "The policy holder may cancel the policy by written notice to the company.",
        "ผู้ถือกรมธรรม์อาจบอกเลิกกรมธรรม์โดยแจ้งเป็นหนังสือไปยังบริษัท",
    ),
    "doc-s03": (
        "The insurer shall pay the claim within thirty days of receiving the documents.",
        "ผู้รับประกันภัยต้องจ่ายค่าสินไหมทดแทนภายในสามสิบวันนับแต่วันที่ได้รับเอกสาร",
    ),
    "doc-s04": (
        "The policy holder may cancel the policy by written notice to the registrar.",
        "ผู้ถือกรมธรรม์อาจบอกเลิกกรมธรรม์โดยแจ้งเป็นหนังสือไปยังนายทะเบียน",
    ),
}


def _item(unit: str, source_lang: str, target_lang: str) -> EvalItem:
    english, thai = UNITS[unit]
    source, reference = (english, thai) if source_lang == "en" else (thai, english)
    return EvalItem(
        id=f"{unit}-{source_lang}-{target_lang}",
        source_lang=source_lang,
        target_lang=target_lang,
        domain="insurance",
        doc_id="doc",
        source=source,
        reference=reference,
        origin="synthetic",
    )


def _items() -> list[EvalItem]:
    return [_item(u, s, t) for s, t in (("en", "th"), ("th", "en")) for u in UNITS]


def _pipeline(memory: InMemoryTranslationMemoryRepository) -> TranslationPipeline:
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository([]),
        memory=memory,
        prompt_builder=PromptBuilder(ROOT / "src" / "parlance" / "prompts"),
        chat_model=FakeChatModel(),
    )


def _copies_memory(pipeline: TranslationPipeline) -> Translate:
    """A 'model' that answers with its best memory example (or the source when it has none)."""

    def translate(request: TranslationRequest) -> TranslationResult:
        result = pipeline.translate(request)
        text = result.memory[0].target_text if result.memory else request.text
        return result.model_copy(update={"text": text})

    return translate


def test_reviewed_entry_for_an_items_own_source_is_not_used_for_that_item() -> None:
    item = _item("doc-s01", "en", "th")
    memory = InMemoryTranslationMemoryRepository(HashingEmbedder())
    # A reviewer approved exactly this item's source and reference, and a near
    # neighbour (another unit) as a control that may be used.
    decisions = reference_decisions([item, _item("doc-s03", "en", "th")], "test")
    outcomes = write_reviews(memory, decisions, clock=lambda: NOW)
    assert [o.status for o in outcomes] == ["written", "written"]
    assert {e.origin for e in memory.entries} == {"reviewed"}

    [result] = run_eval([item], [mode_variant(Mode.FULL)], _pipeline(memory).translate, [])
    assert result.result is not None
    assert [m.source_text for m in result.result.memory] == [UNITS["doc-s03"][0]]
    assert all(m.target_text != item.reference for m in result.result.memory)


def test_reviewed_entry_with_only_the_items_reference_is_not_used_either() -> None:
    item = _item("doc-s02", "en", "th")
    memory = InMemoryTranslationMemoryRepository(HashingEmbedder())
    other_source = ReviewDecision(
        action="correct",
        source_text="The holder may cancel the policy by written notice to the company.",
        target_text=item.reference,
        source_lang="en",
        target_lang="th",
        reviewer="a",
    )
    write_reviews(memory, [other_source], clock=lambda: NOW)
    [result] = run_eval([item], [mode_variant(Mode.FULL)], _pipeline(memory).translate, [])
    assert result.memory_matches == 0


def test_split_keeps_both_directions_of_a_unit_together() -> None:
    items = _items()
    split = split_by_unit(items, review_fraction=0.5)
    reviewed = {unit_id(i) for i in split.reviewed}
    evaluated = {unit_id(i) for i in split.evaluated}
    assert reviewed == {"doc-s01", "doc-s02"}
    assert evaluated == {"doc-s03", "doc-s04"}
    assert len(split.reviewed) == len(split.evaluated) == 4
    assert {i.pair_label for i in split.evaluated} == {"en->th", "th->en"}


def test_split_is_per_document_and_rounds_up() -> None:
    items = [
        *_items(),
        _item("doc-s01", "en", "th").model_copy(update={"id": "x-s01-en-th", "doc_id": "x"}),
    ]
    split = split_by_unit(items, review_fraction=0.25)
    assert {i.id for i in split.reviewed} == {
        "doc-s01-en-th",
        "doc-s01-th-en",
        "x-s01-en-th",
    }
    with pytest.raises(ValueError, match="between 0 and 1"):
        split_by_unit(items, review_fraction=1.0)


def test_experiment_writes_back_the_reviewed_part_and_compares_paired() -> None:
    baseline = InMemoryTranslationMemoryRepository(HashingEmbedder())
    write_back = InMemoryTranslationMemoryRepository(HashingEmbedder())
    run = run_write_back_experiment(
        _items(),
        baseline_translate=_copies_memory(_pipeline(baseline)),
        write_back_translate=_copies_memory(_pipeline(write_back)),
        write_back_memory=write_back,
        glossary=[],
        clock=lambda: NOW,
    )

    assert [o.status for o in run.review_outcomes] == ["written"] * 4
    assert len(write_back) == 4
    assert len(baseline) == 0
    assert [r.mode for r in run.results] == [BASELINE_LABEL] * 4 + [WRITE_BACK_LABEL] * 4
    assert {r.item_id for r in run.results} == {i.id for i in run.split.evaluated}

    rows = {(row.pair, row.mode): row for row in run.rows}
    for pair in ("en->th", "th->en"):
        without, with_write_back = rows[(pair, BASELINE_LABEL)], rows[(pair, WRITE_BACK_LABEL)]
        assert without.memory_hit_rate == 0.0
        assert with_write_back.memory_hit_rate == 1.0
        assert (with_write_back.chrf or 0) > (without.chrf or 0)
    chrf = [c for c in run.comparisons if c.metric == "chrf"]
    assert {c.pair for c in chrf} == {"en->th", "th->en"}
    assert all(c.n_paired == 2 and c.delta > 0 for c in chrf)

    report = render_write_back_report(run, ["# Write-back"])
    assert "| en->th | 2 |" in report
    assert "0% → 100%" in report
    assert "4 items written back as reviewed translations" in report
