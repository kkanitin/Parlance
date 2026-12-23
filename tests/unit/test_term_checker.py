from parlance.glossary.consistency import occurrences, renderings_used
from parlance.glossary.importer import reverse_terms
from parlance.glossary.term_checker import check_terms, check_terms_detailed
from parlance.models import GlossaryTerm
from parlance.profiles import get_profile


def _by_id(terms: list[GlossaryTerm], *ids: str) -> list[GlossaryTerm]:
    index = {t.term_id: t for t in terms}
    return [index[i] for i in ids]


def test_hit_and_missed(glossary_terms: list[GlossaryTerm]) -> None:
    expected = _by_id(glossary_terms, "ins-001", "ins-005")
    report = check_terms(
        expected, "ผู้เอาประกันภัยต้องชำระเงินตรงเวลา", get_profile("th"), glossary=glossary_terms
    )
    assert report.hit == ["ins-001"]
    assert report.missed == ["ins-005"]
    assert report.forbidden_used == []
    assert report.accuracy == 0.5


def test_forbidden_variant_flagged(glossary_terms: list[GlossaryTerm]) -> None:
    expected = _by_id(glossary_terms, "ins-004")
    report = check_terms(
        expected, "โปรดอ่านนโยบายของท่าน", get_profile("th"), glossary=glossary_terms
    )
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
    report = check_terms([term], "ผู้รับประกันภัยจะติดต่อกลับ", get_profile("th"), glossary=[term])
    assert report.hit == ["x"]
    assert report.forbidden_used == []


def test_english_target_allows_plural(glossary_terms: list[GlossaryTerm]) -> None:
    reverse = reverse_terms(glossary_terms)
    expected = _by_id(reverse, "ins-006~rev", "ins-008~rev")
    report = check_terms(
        expected, "Claims are paid after the Deductible.", get_profile("en"), glossary=reverse
    )
    assert report.hit == ["ins-006~rev", "ins-008~rev"]


def test_no_expected_terms_has_no_accuracy() -> None:
    assert check_terms([], "anything", get_profile("en"), glossary=[]).accuracy is None


def _term(term_id: str, target_term: str, *, forbidden: tuple[str, ...] = ()) -> GlossaryTerm:
    return GlossaryTerm(
        term_id=term_id,
        source_lang="en",
        target_lang="th",
        domain="insurance",
        source_term=term_id,
        target_term=target_term,
        forbidden_variants=list(forbidden),
    )


# Thai stands in for any substring-matched language; the rule itself is language-neutral.
POLICY = _term("policy", "กรมธรรม์")
POLICYHOLDER = _term("policyholder", "ผู้ถือกรมธรรม์")


def test_term_inside_a_longer_glossary_term_is_not_a_hit() -> None:
    # "policy" expected; the output only has "policyholder", which contains it.
    report = check_terms(
        [POLICY], "ผู้ถือกรมธรรม์ต้องชำระเบี้ย", get_profile("th"), glossary=[POLICY, POLICYHOLDER]
    )
    assert report.hit == []
    assert report.missed == ["policy"]


def test_term_on_its_own_next_to_the_longer_term_is_a_hit() -> None:
    report = check_terms(
        [POLICY, POLICYHOLDER],
        "ผู้ถือกรมธรรม์ต้องอ่านกรมธรรม์",
        get_profile("th"),
        glossary=[POLICY, POLICYHOLDER],
    )
    assert report.hit == ["policy", "policyholder"]


def test_without_the_longer_term_in_the_glossary_the_substring_still_counts() -> None:
    # The rule mirrors the source matcher: only glossary terms claim longer spans.
    report = check_terms([POLICY], "ผู้ถือกรมธรรม์", get_profile("th"), glossary=[POLICY])
    assert report.hit == ["policy"]


def test_forbidden_variant_inside_a_longer_glossary_term_is_not_flagged() -> None:
    insurer = _term("insurer", "ผู้รับประกันภัย", forbidden=("ประกันภัย",))
    insurance_contract = _term("insurance contract", "สัญญาประกันภัย")
    detail = check_terms_detailed(
        [insurer],
        "สัญญาประกันภัยนี้",  # the variant only occurs inside another glossary term
        get_profile("th"),
        glossary=[insurer, insurance_contract],
    )
    assert detail.report.forbidden_used == []
    assert detail.report.missed == ["insurer"]
    assert detail.containing == ["สัญญาประกันภัย"]


def test_containing_terms_of_another_language_are_ignored() -> None:
    other_language = POLICYHOLDER.model_copy(update={"target_lang": "en"})
    report = check_terms(
        [POLICY], "ผู้ถือกรมธรรม์", get_profile("th"), glossary=[POLICY, other_language]
    )
    assert report.hit == ["policy"]


def test_digits_match_in_any_script() -> None:
    act = _term("act", "พ.ร.บ. พ.ศ. 2535", forbidden=("กฎหมายปี 2535",))
    thai = get_profile("th")
    report = check_terms([act], "ตาม พ.ร.บ. พ.ศ. ๒๕๓๕", thai, glossary=[act])
    assert (report.hit, report.forbidden_used) == (["act"], [])
    detail = check_terms_detailed([act], "ตามกฎหมายปี ๒๕๓๕", thai, glossary=[act])
    assert (detail.report.missed, detail.report.forbidden_used) == (["act"], ["act"])
    assert detail.forbidden_found == {"act": "กฎหมายปี 2535"}  # as the glossary writes it


def test_a_longer_term_is_blanked_whatever_its_digits() -> None:
    short, longer = _term("short", "ข้อ 1"), _term("long", "ข้อ 1 ทวิ")
    report = check_terms([short], "ตามข้อ ๑ ทวิ", get_profile("th"), glossary=[short, longer])
    assert report.missed == ["short"]


def test_consistency_reads_digits_in_any_script() -> None:
    thai = get_profile("th")
    assert renderings_used("ตาม พ.ศ. ๒๕๓๕", ["พ.ศ. 2535"], thai) == ["พ.ศ. 2535"]
    assert occurrences("มาตรา 5", "มาตรา ๕ และมาตรา 5", thai) == 2
