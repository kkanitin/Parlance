"""Write-back of reviewed translations to translation memory (PAR-60)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from parlance.models import (
    LangPair,
    ReviewDecision,
    ReviewProvenance,
    TranslationMemoryEntry,
)
from parlance.translation_memory.embedder import HashingEmbedder
from parlance.translation_memory.importer import TranslationMemoryImportError, read_memory_file
from parlance.translation_memory.repository import (
    InMemoryTranslationMemoryRepository,
    content_hash,
)
from parlance.translation_memory.review import write_reviews

FIRST_REVIEW = datetime(2026, 11, 8, 9, 0, tzinfo=UTC)
SECOND_REVIEW = datetime(2026, 11, 8, 10, 0, tzinfo=UTC)

GRACE_EN = "If the premium is not paid within the grace period, the policy lapses."
GRACE_TH = "หากไม่ชำระเบี้ยประกันภัยภายในระยะเวลาผ่อนผัน กรมธรรม์จะสิ้นผลบังคับ"
GRACE_TH_MACHINE = "ถ้าไม่จ่ายเบี้ยในช่วงผ่อนผัน กรมธรรม์จะหมดอายุ"
FLOOD_TH = "ผู้รับประกันภัยจะชดใช้ค่าสินไหมทดแทนสำหรับความเสียหายที่เกิดจากอุทกภัย"
FLOOD_EN = "The insurer shall indemnify the insured for loss caused by flood."


def _repository(*entries: TranslationMemoryEntry) -> InMemoryTranslationMemoryRepository:
    return InMemoryTranslationMemoryRepository(HashingEmbedder(), entries)


def _decision(**overrides: object) -> ReviewDecision:
    values: dict[str, object] = {
        "action": "correct",
        "source_text": GRACE_EN,
        "target_text": GRACE_TH,
        "machine_output": GRACE_TH_MACHINE,
        "source_lang": "en",
        "target_lang": "th",
        "reviewer": "reviewer-a",
        "request_id": "run-2026-11-08",
    }
    return ReviewDecision.model_validate(values | overrides)


def test_corrected_segment_is_stored_with_provenance(en_th: LangPair) -> None:
    repository = _repository()
    [outcome] = write_reviews(repository, [_decision()], clock=lambda: FIRST_REVIEW)
    assert (outcome.status, outcome.action) == ("written", "corrected")

    [entry] = repository.entries
    assert entry.origin == "reviewed"
    assert entry.review == ReviewProvenance(
        reviewer="reviewer-a",
        reviewed_at=FIRST_REVIEW,
        action="corrected",
        machine_output=GRACE_TH_MACHINE,
        request_id="run-2026-11-08",
    )
    assert (entry.source_locale, entry.target_locale) == (en_th.source_locale, en_th.target_locale)


def test_reviewed_entry_is_retrieved_for_same_and_similar_source_en_th(en_th: LangPair) -> None:
    repository = _repository()
    write_reviews(repository, [_decision()], clock=lambda: FIRST_REVIEW)

    [same] = repository.search(en_th, "insurance", GRACE_EN, limit=3)
    assert (same.target_text, same.score) == (GRACE_TH, 1.0)
    similar = "If the premium is not paid within the grace period, the cover lapses."
    [match] = repository.search(en_th, "insurance", similar, limit=3)
    assert match.target_text == GRACE_TH
    assert 0.5 < match.score < 1.0


def test_reviewed_entry_is_retrieved_for_same_and_similar_source_th_en(th_en: LangPair) -> None:
    repository = _repository()
    approve = _decision(
        action="approve",
        source_text=FLOOD_TH,
        target_text=None,
        machine_output=FLOOD_EN,
        source_lang="th",
        target_lang="en",
    )
    [outcome] = write_reviews(repository, [approve], clock=lambda: FIRST_REVIEW)
    assert (outcome.status, outcome.action) == ("written", "approved")

    [same] = repository.search(th_en, "insurance", FLOOD_TH, limit=3)
    assert same.target_text == FLOOD_EN
    similar = "ผู้รับประกันภัยจะชดใช้ค่าสินไหมทดแทนสำหรับความเสียหายที่เกิดจากอัคคีภัย"
    [match] = repository.search(th_en, "insurance", similar, limit=3)
    assert match.target_text == FLOOD_EN
    assert 0.5 < match.score < 1.0


def test_only_the_reviewed_direction_is_stored(th_en: LangPair) -> None:
    repository = _repository()
    write_reviews(repository, [_decision()], clock=lambda: FIRST_REVIEW)
    assert repository.search(th_en, "insurance", GRACE_TH, limit=3) == []


def test_reviewing_the_same_segment_twice_keeps_one_entry_with_the_latest_target(
    en_th: LangPair,
) -> None:
    repository = _repository()
    first = _decision(action="approve", target_text=None, machine_output=GRACE_TH_MACHINE)
    write_reviews(repository, [first], clock=lambda: FIRST_REVIEW)
    # Same segment, different spacing, corrected by someone else later.
    second = _decision(source_text=GRACE_EN.replace(" ", "  "), reviewer="reviewer-b")
    [outcome] = write_reviews(repository, [second], clock=lambda: SECOND_REVIEW)

    assert (outcome.status, outcome.action) == ("updated", "corrected")
    [entry] = repository.entries
    assert entry.target_text == GRACE_TH
    assert entry.review is not None
    assert (entry.review.reviewer, entry.review.reviewed_at) == ("reviewer-b", SECOND_REVIEW)
    assert [m.target_text for m in repository.search(en_th, "insurance", GRACE_EN, 3)] == [GRACE_TH]


def test_same_segment_twice_in_one_batch_keeps_the_last(en_th: LangPair) -> None:
    repository = _repository()
    outcomes = write_reviews(
        repository,
        [_decision(target_text="ฉบับแรก"), _decision()],
        clock=lambda: FIRST_REVIEW,
    )
    assert [o.status for o in outcomes] == ["written", "updated"]
    assert [e.target_text for e in repository.entries] == [GRACE_TH]


def test_review_key_includes_direction_and_domain() -> None:
    repository = _repository()
    write_reviews(
        repository,
        [_decision(), _decision(domain="banking"), _decision(target_locale="th-XX")],
        clock=lambda: FIRST_REVIEW,
    )
    assert len(repository) == 3


def test_correction_supersedes_an_imported_entry_with_the_same_source(en_th: LangPair) -> None:
    imported = TranslationMemoryEntry(
        source_lang="en",
        target_lang="th",
        source_locale="en-GB",
        target_locale="th-TH",
        domain="insurance",
        source_text=GRACE_EN,
        target_text=GRACE_TH_MACHINE,
        origin="public",
    )
    repository = _repository(imported)
    assert [m.target_text for m in repository.search(en_th, "insurance", GRACE_EN, 3)] == [
        GRACE_TH_MACHINE
    ]

    write_reviews(repository, [_decision()], clock=lambda: FIRST_REVIEW)
    assert len(repository) == 2  # the imported row is kept, with its own provenance
    assert [m.target_text for m in repository.search(en_th, "insurance", GRACE_EN, 3)] == [GRACE_TH]


def test_approving_an_imported_pair_adds_a_reviewed_row_with_its_own_hash() -> None:
    imported = TranslationMemoryEntry(
        source_lang="en",
        target_lang="th",
        source_locale="en-GB",
        target_locale="th-TH",
        domain="insurance",
        source_text=GRACE_EN,
        target_text=GRACE_TH,
        origin="public",
    )
    repository = _repository(imported)
    approve = _decision(action="approve", target_text=GRACE_TH, machine_output=None)
    [outcome] = write_reviews(repository, [approve], clock=lambda: FIRST_REVIEW)

    assert outcome.status == "written"
    imported_row, reviewed_row = repository.entries
    assert content_hash(imported_row, "x") != content_hash(reviewed_row, "x")


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"action": "approve"}, "use correct"),
        ({"target_text": GRACE_TH_MACHINE}, "use approve"),
        ({"action": "correct", "target_text": " "}, "needs the corrected target text"),
        ({"action": "approve", "target_text": None, "machine_output": None}, "approve needs"),
        ({"source_text": "  "}, "source text is empty"),
        ({"reviewer": ""}, "reviewer is empty"),
        ({"source_lang": "xx"}, "No profile"),
        ({"target_lang": "en"}, "same"),
        ({"domain": " "}, "no domain: choose a domain"),
    ],
)
def test_invalid_decisions_are_rejected_without_writing(
    overrides: dict[str, object], reason: str
) -> None:
    repository = _repository()
    outcomes = write_reviews(
        repository, [_decision(**overrides), _decision(source_text=FLOOD_EN)], clock=_now
    )
    rejected, written = outcomes
    assert rejected.status == "rejected"
    assert rejected.reason
    assert reason in rejected.reason
    assert (written.index, written.status) == (1, "written")
    assert [e.source_text for e in repository.entries] == [FLOOD_EN]


def _now() -> datetime:
    return FIRST_REVIEW


def test_save_reviewed_refuses_unreviewed_entries() -> None:
    entry = TranslationMemoryEntry(
        source_lang="en",
        target_lang="th",
        source_locale="en-GB",
        target_locale="th-TH",
        domain="insurance",
        source_text=GRACE_EN,
        target_text=GRACE_TH,
        origin="synthetic",
    )
    with pytest.raises(ValueError, match="reviewed entries only"):
        _repository().save_reviewed([entry])


def test_provenance_is_required_exactly_for_reviewed_entries() -> None:
    values: dict[str, object] = {
        "source_lang": "en",
        "target_lang": "th",
        "source_locale": "en-GB",
        "target_locale": "th-TH",
        "domain": "insurance",
        "source_text": GRACE_EN,
        "target_text": GRACE_TH,
    }
    provenance = ReviewProvenance(reviewer="a", reviewed_at=FIRST_REVIEW, action="approved")
    with pytest.raises(ValueError, match="needs review provenance"):
        TranslationMemoryEntry.model_validate(values | {"origin": "reviewed"})
    with pytest.raises(ValueError, match="only for reviewed entries"):
        TranslationMemoryEntry.model_validate(values | {"origin": "public", "review": provenance})


def test_memory_import_cannot_write_reviewed_rows(tmp_path: Path) -> None:
    path = tmp_path / "memory.csv"
    path.write_text(
        "source_lang,target_lang,domain,source_text,target_text,origin\n"
        f"en,th,insurance,{GRACE_EN.replace(',', '')},{GRACE_TH},reviewed\n",
        encoding="utf-8",
    )
    with pytest.raises(TranslationMemoryImportError, match="needs review provenance"):
        read_memory_file(path)
