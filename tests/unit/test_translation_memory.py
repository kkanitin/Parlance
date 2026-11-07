from parlance.models import LangPair, TranslationMemoryEntry
from parlance.profiles import get_profile
from parlance.translation_memory.embedder import HashingEmbedder
from parlance.translation_memory.ranking import Candidate, rerank
from parlance.translation_memory.repository import InMemoryTranslationMemoryRepository


def _entry(source: str, target: str, **kwargs: str) -> TranslationMemoryEntry:
    values = {
        "source_lang": "en",
        "target_lang": "th",
        "source_locale": "en-GB",
        "target_locale": "th-TH",
        "domain": "insurance",
        "source_text": source,
        "target_text": target,
        "origin": "synthetic",
    }
    return TranslationMemoryEntry.model_validate(values | kwargs)


GRACE = _entry(
    "If the premium is not paid within the grace period, the policy lapses.",
    "หากไม่ชำระเบี้ยประกันภัยภายในระยะเวลาผ่อนผัน กรมธรรม์จะสิ้นผลบังคับ",
)
FIRE = _entry(
    "The insurer shall indemnify the insured for loss caused by flood.",
    "ผู้รับประกันภัยจะชดใช้ค่าสินไหมทดแทนให้แก่ผู้เอาประกันภัยสำหรับความเสียหายที่เกิดจากอุทกภัย",
)
UNRELATED = _entry("Our office is closed on public holidays.", "สำนักงานปิดทำการในวันหยุดนักขัตฤกษ์")


def _repository(*entries: TranslationMemoryEntry) -> InMemoryTranslationMemoryRepository:
    return InMemoryTranslationMemoryRepository(
        HashingEmbedder(), entries or (GRACE, FIRE, UNRELATED)
    )


def test_exact_match_ranks_first_with_full_score(en_th: LangPair) -> None:
    matches = _repository().search(en_th, "insurance", GRACE.source_text, limit=3)
    assert matches[0].source_text == GRACE.source_text
    assert matches[0].target_text == GRACE.target_text
    assert matches[0].score == 1.0


def test_similar_segment_is_found_and_unrelated_ones_are_dropped(en_th: LangPair) -> None:
    matches = _repository().search(
        en_th, "insurance", "The insurer shall indemnify the insured for loss caused by fire.", 3
    )
    assert [m.source_text for m in matches] == [FIRE.source_text]
    assert 0.5 < matches[0].score < 1.0


def test_matches_never_cross_language_pair_or_domain(en_th: LangPair, th_en: LangPair) -> None:
    other_domain = GRACE.model_copy(update={"domain": "banking"})
    other_locale = GRACE.model_copy(update={"target_locale": "th-XX"})
    reverse = _entry(
        GRACE.target_text,
        GRACE.source_text,
        source_lang="th",
        target_lang="en",
        source_locale="th-TH",
        target_locale="en-GB",
    )
    repository = _repository(other_domain, other_locale, reverse)
    assert repository.search(en_th, "insurance", GRACE.source_text, 3) == []
    [match] = repository.search(th_en, "insurance", GRACE.target_text, 3)
    assert match.target_text == GRACE.source_text


def test_limit_and_duplicate_entries(en_th: LangPair) -> None:
    repository = _repository(GRACE, GRACE, FIRE)
    assert len(repository) == 2
    assert len(repository.search(en_th, "insurance", GRACE.source_text, 1)) == 1
    assert repository.search(en_th, "insurance", GRACE.source_text, 0) == []


def test_min_score_is_configurable(en_th: LangPair) -> None:
    strict = InMemoryTranslationMemoryRepository(HashingEmbedder(), [FIRE], min_score=0.99)
    query = "The insurer shall indemnify the insured for loss caused by fire."
    assert strict.search(en_th, "insurance", query, 3) == []


def test_rerank_uses_profile_normalization_and_deduplicates() -> None:
    candidates = [
        Candidate("Claims  are PAID.", "จ่าย", cosine=0.2),
        Candidate("Claims  are PAID.", "จ่าย", cosine=0.9),
        Candidate("Something else entirely", "อื่น", cosine=-0.3),
    ]
    matches = rerank("claims are paid.", candidates, get_profile("en"), limit=5, min_score=0.5)
    assert len(matches) == 1
    assert matches[0].score == 0.95  # 0.5 * cosine 0.9 + 0.5 * fuzzy 1.0
