from parlance.glossary.importer import reverse_terms
from parlance.glossary.matcher import GlossaryMatcher
from parlance.models import GlossaryTerm
from parlance.profiles import get_profile


def _ids(matcher: GlossaryMatcher, text: str) -> list[str]:
    return [t.term_id for t in matcher.find_terms(text)]


def test_english_terms_found_in_order(glossary_terms: list[GlossaryTerm]) -> None:
    matcher = GlossaryMatcher(glossary_terms, get_profile("en"))
    text = "The insurer will pay the sum insured, less the deductible."
    assert _ids(matcher, text) == ["ins-002", "ins-009", "ins-008"]


def test_longest_match_wins(glossary_terms: list[GlossaryTerm]) -> None:
    matcher = GlossaryMatcher(glossary_terms, get_profile("en"))
    # "policyholder" must not also count as "policy"; "sum insured" not as "insured".
    assert _ids(matcher, "The policyholder chose a higher sum insured.") == ["ins-003", "ins-009"]


def test_english_plurals_and_case(glossary_terms: list[GlossaryTerm]) -> None:
    matcher = GlossaryMatcher(glossary_terms, get_profile("en"))
    assert _ids(matcher, "All CLAIMS under these Policies are reviewed.") == ["ins-006", "ins-004"]


def test_english_requires_word_boundaries(glossary_terms: list[GlossaryTerm]) -> None:
    matcher = GlossaryMatcher(glossary_terms, get_profile("en"), fuzzy_threshold=None)
    assert _ids(matcher, "The claimant disclaimed it.") == []


def test_hyphen_or_space_variants_match(glossary_terms: list[GlossaryTerm]) -> None:
    matcher = GlossaryMatcher(glossary_terms, get_profile("en"), fuzzy_threshold=None)
    assert _ids(matcher, "Any pre existing condition is excluded.") == ["ins-015"]


def test_fuzzy_catches_typo_and_reports_score(glossary_terms: list[GlossaryTerm]) -> None:
    matcher = GlossaryMatcher(glossary_terms, get_profile("en"))
    [hit] = matcher.find("Please note the endorsment attached.")
    assert hit.term.term_id == "ins-012"
    assert 92 <= hit.fuzzy_score < 100


def test_fuzzy_can_be_disabled(glossary_terms: list[GlossaryTerm]) -> None:
    matcher = GlossaryMatcher(glossary_terms, get_profile("en"), fuzzy_threshold=None)
    assert matcher.find("Please note the endorsment attached.") == []


def test_thai_terms_found_without_spaces(glossary_terms: list[GlossaryTerm]) -> None:
    matcher = GlossaryMatcher(reverse_terms(glossary_terms), get_profile("th"))
    text = "ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัยภายในระยะเวลาผ่อนผัน"
    assert _ids(matcher, text) == ["ins-001~rev", "ins-005~rev", "ins-014~rev"]


def test_thai_term_inside_a_tokenizer_compound() -> None:
    # newmm returns "ตามเงื่อนไข" as a single token; matching must still find "เงื่อนไข".
    term = GlossaryTerm(
        term_id="cond",
        source_lang="th",
        target_lang="en",
        domain="insurance",
        source_term="เงื่อนไข",
        target_term="condition",
    )
    th = get_profile("th")
    assert "เงื่อนไข" not in th.tokenize("ตามเงื่อนไขกรมธรรม์")
    assert _ids(GlossaryMatcher([term], th), "ตามเงื่อนไขกรมธรรม์") == ["cond"]


def test_thai_longest_match_wins(glossary_terms: list[GlossaryTerm]) -> None:
    # "ค่าสินไหมทดแทน" (indemnity) is inside the claim term; only the claim should hit.
    matcher = GlossaryMatcher(reverse_terms(glossary_terms), get_profile("th"))
    assert _ids(matcher, "การเรียกร้องค่าสินไหมทดแทนถูกปฏิเสธ") == ["ins-006~rev"]


def test_thai_zero_width_space_does_not_break_match(glossary_terms: list[GlossaryTerm]) -> None:
    matcher = GlossaryMatcher(reverse_terms(glossary_terms), get_profile("th"))
    zwsp = chr(0x200B)
    assert _ids(matcher, f"ข้อ{zwsp}ยกเว้น") == ["ins-010~rev"]
