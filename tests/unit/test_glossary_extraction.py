"""Glossary candidate extraction (PAR-68): planted term pairs come back, with evidence the
pipeline's own matcher and post-check agree with."""

from pathlib import Path

import pytest

from parlance.glossary.extraction import Candidate, ExtractionOptions, extract_candidates
from parlance.glossary.importer import read_glossary_csv
from parlance.glossary.matcher import GlossaryMatcher
from parlance.glossary.term_checker import check_terms
from parlance.models import GlossaryTerm
from parlance.profiles import get_profile
from parlance.translation_memory.importer import read_memory_file

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "glossary_extraction" / "pairs.csv"
# The term pairs planted in the fixture (en, th).
PLANTED = [
    ("policyholder", "ผู้ถือกรมธรรม์"),
    ("premium", "เบี้ยประกันภัย"),
    ("sum insured", "จำนวนเงินเอาประกันภัย"),
    ("claim", "การเรียกร้องค่าสินไหมทดแทน"),
    ("waiting period", "ระยะเวลารอคอย"),
    ("grace period", "ระยะเวลาผ่อนผัน"),
    ("deductible", "ความเสียหายส่วนแรก"),
]
TOP = 12


def _pairs(direction: str) -> list[tuple[str, str]]:
    pairs = [(e.source_text, e.target_text) for e in read_memory_file(FIXTURE)]
    return pairs if direction == "en-th" else [(t, s) for s, t in pairs]


def _extract(direction: str) -> list[Candidate]:
    source, target = direction.split("-")
    return extract_candidates(_pairs(direction), get_profile(source), get_profile(target))


def _planted(direction: str) -> list[tuple[str, str]]:
    return PLANTED if direction == "en-th" else [(t, s) for s, t in PLANTED]


@pytest.mark.parametrize("direction", ["en-th", "th-en"])
def test_every_planted_pair_is_in_the_top_candidates(direction: str) -> None:
    top = {(c.source_term, c.target_term) for c in _extract(direction)[:TOP]}
    assert set(_planted(direction)) <= top


def test_planted_terms_span_several_tokens() -> None:
    # The fixture really tests multi-token recovery: these are not single tokens.
    assert len(get_profile("en").tokenize("waiting period")) == 2
    assert len(get_profile("th").tokenize("การเรียกร้องค่าสินไหมทดแทน")) > 1
    assert len(get_profile("th").tokenize("จำนวนเงินเอาประกันภัย")) > 1


@pytest.mark.parametrize(
    ("direction", "fragments"),
    [("en-th", {"sum", "insured"}), ("th-en", {"จำนวนเงิน", "เรียกร้อง", "ค่าสินไหมทดแทน"})],
)
def test_a_fragment_of_a_longer_term_is_not_reported(direction: str, fragments: set[str]) -> None:
    sources = {c.source_term for c in _extract(direction)}
    assert not fragments & sources


@pytest.mark.parametrize("direction", ["en-th", "th-en"])
def test_examples_agree_with_the_matcher_and_the_post_check(direction: str) -> None:
    source_lang, target_lang = direction.split("-")
    source, target = get_profile(source_lang), get_profile(target_lang)
    candidates = _extract(direction)
    assert candidates
    for index, candidate in enumerate(candidates):
        term = GlossaryTerm(
            term_id=f"c-{index}",
            source_lang=source_lang,
            target_lang=target_lang,
            domain="insurance",
            source_term=candidate.source_term,
            target_term=candidate.target_term,
        )
        matcher = GlossaryMatcher([term], source, fuzzy_threshold=None)
        assert candidate.examples
        assert len(candidate.examples) <= 3
        assert candidate.pair_count <= candidate.source_count
        for example in candidate.examples:
            assert matcher.find_terms(example.source_text) == [term]
            report = check_terms([term], example.target_text, target, glossary=[term])
            assert report.hit == [term.term_id]


def test_a_less_frequent_target_is_listed_as_an_alternative() -> None:
    [claim] = [c for c in _extract("en-th") if c.source_term == "claim"]
    assert claim.target_term == "การเรียกร้องค่าสินไหมทดแทน"
    assert [(a.target_term, a.pair_count) for a in claim.alternatives] == [("เคลม", 3)]
    assert claim.source_count == 9  # "claims" counts too, as the matcher finds it
    assert claim.pair_count == 6


def test_the_same_input_gives_the_same_output() -> None:
    first = [c.model_dump() for c in _extract("en-th")]
    assert first == [c.model_dump() for c in _extract("en-th")]
    ranks = [(-c.score, -c.pair_count, c.source_term) for c in _extract("en-th")]
    assert ranks == sorted(ranks)


def test_min_count_drops_rare_terms() -> None:
    options = ExtractionOptions(min_count=5)
    candidates = extract_candidates(_pairs("en-th"), get_profile("en"), get_profile("th"), options)
    assert {c.source_term for c in candidates} >= {"premium", "period"}
    assert all(c.pair_count >= 5 for c in candidates)
    assert "policyholder" not in {c.source_term for c in candidates}  # 4 pairs


@pytest.mark.parametrize(
    ("target_lang", "pairs", "term"),
    [
        (
            "ja",
            [
                ("The premium is paid monthly.", "保険料は毎月支払われる。"),
                ("The insurer refunds the premium.", "保険者は保険料を返還する。"),
                ("Pay the premium by the due date.", "期日までに保険料を支払う。"),
                ("The insurer may cancel the contract.", "保険者は契約を解除することができる。"),
            ],
            "保険料",
        ),
        (
            "vi",
            [
                ("The premium is paid monthly.", "Phí bảo hiểm được trả hằng tháng."),
                ("The insurer refunds the premium.", "Công ty hoàn lại phí bảo hiểm."),
                ("Pay the premium on time.", "Hãy đóng phí bảo hiểm đúng hạn."),
                ("The insurer may cancel the contract.", "Công ty có thể hủy hợp đồng."),
            ],
            "phí bảo hiểm",
        ),
    ],
)
def test_japanese_and_vietnamese_samples_run(
    target_lang: str, pairs: list[tuple[str, str]], term: str
) -> None:
    candidates = extract_candidates(pairs, get_profile("en"), get_profile(target_lang))
    assert ("premium", term) in {(c.source_term, c.target_term) for c in candidates}
    reverse = [(t, s) for s, t in pairs]
    extract_candidates(reverse, get_profile(target_lang), get_profile("en"))


def test_no_pairs_gives_no_candidates() -> None:
    assert extract_candidates([], get_profile("en"), get_profile("th")) == []


# Term glossaries. The software-docs glossary also holds fixed phrases ("No one has
# reviewed it"), which extraction is not meant to propose.
GLOSSARIES = [
    ROOT / "data" / "glossary.csv",
    ROOT / "tests" / "fixtures" / "logistics_domain" / "glossary.csv",
    *sorted((ROOT / "data" / "public").glob("*/glossary.csv")),
]


# ของ is "of" almost everywhere and "goods" only here (shipper); extraction proposes
# ผู้ส่ง for it and the reviewer completes the term.
EDGE_EXCEPTIONS = {"ผู้ส่งของ"}


@pytest.mark.parametrize("path", GLOSSARIES, ids=lambda path: path.parent.name)
def test_no_glossary_term_starts_or_ends_with_a_function_word(path: Path) -> None:
    # Function words cut candidates at their edges, so one that opens a real term
    # (Thai ผู้, Vietnamese người) would hide that term from extraction.
    for term in read_glossary_csv(path):
        for lang, text in (
            (term.source_lang, term.source_term),
            (term.target_lang, term.target_term),
        ):
            if text in EDGE_EXCEPTIONS:
                continue
            profile = get_profile(lang)
            tokens = profile.tokenize(profile.normalize(text))
            words = profile.function_words()
            assert tokens[0] not in words, (term.term_id, text)
            assert tokens[-1] not in words, (term.term_id, text)
