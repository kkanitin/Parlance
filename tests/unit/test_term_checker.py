from parlance.glossary.importer import reverse_terms
from parlance.models import GlossaryTerm
from parlance.pipeline.term_checker import check_terms
from parlance.profiles import get_profile


def _by_id(terms: list[GlossaryTerm], *ids: str) -> list[GlossaryTerm]:
    index = {t.term_id: t for t in terms}
    return [index[i] for i in ids]


def test_hit_and_missed(glossary_terms: list[GlossaryTerm]) -> None:
    expected = _by_id(glossary_terms, "ins-001", "ins-005")
    report = check_terms(expected, "ผู้เอาประกันภัยต้องชำระเงินตรงเวลา", get_profile("th"))
    assert report.hit == ["ins-001"]
    assert report.missed == ["ins-005"]
    assert report.forbidden_used == []
    assert report.accuracy == 0.5


def test_forbidden_variant_flagged(glossary_terms: list[GlossaryTerm]) -> None:
    expected = _by_id(glossary_terms, "ins-004")
    report = check_terms(expected, "โปรดอ่านนโยบายของท่าน", get_profile("th"))
    assert report.missed == ["ins-004"]
    assert report.forbidden_used == ["ins-004"]


def test_forbidden_substring_of_approved_term_is_not_flagged() -> None:
    term = GlossaryTerm(
        term_id="x",
        source_lang="en",
        target_lang="th",
        domain="insurance",
        source_term="insurer",
        target_term="ผู้รับประกันภัย",
        forbidden_variants=["ประกันภัย"],  # substring of the approved term
    )
    report = check_terms([term], "ผู้รับประกันภัยจะติดต่อกลับ", get_profile("th"))
    assert report.hit == ["x"]
    assert report.forbidden_used == []


def test_english_target_allows_plural(glossary_terms: list[GlossaryTerm]) -> None:
    expected = _by_id(reverse_terms(glossary_terms), "ins-006~rev", "ins-008~rev")
    report = check_terms(expected, "Claims are paid after the Deductible.", get_profile("en"))
    assert report.hit == ["ins-006~rev", "ins-008~rev"]


def test_no_expected_terms_has_no_accuracy() -> None:
    assert check_terms([], "anything", get_profile("en")).accuracy is None
