from pathlib import Path

import pytest

from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, LangPair, Mode, TranslationRequest
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import TranslationPipeline
from parlance.profiles.registry import UnknownLanguageError
from parlance.terminology_qa import TerminologyChecker, TerminologyQaRequest, check_pair
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from tests.fakes import FakeChatModel

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"
DECOMPOSED_SARA_AM = "ํา"  # ํ + า, how some Thai input methods type ำ


@pytest.fixture
def glossary(glossary_terms: list[GlossaryTerm]) -> InMemoryGlossaryRepository:
    return InMemoryGlossaryRepository(glossary_terms + reverse_terms(glossary_terms))


def test_en_th_hit_missed_and_forbidden(glossary: InMemoryGlossaryRepository) -> None:
    report = check_pair(
        "The insured must pay the premium. Read your policy.",
        "ผู้เอาประกันภัยต้องชำระค่าพรีเมียม โปรดอ่านนโยบายของท่าน",
        "en",
        "th",
        glossary,
    )
    assert report.lang_pair == "en-GB->th-TH"
    assert report.segments == 2
    assert report.report.hit == ["ins-001"]
    assert report.report.missed == ["ins-005", "ins-004"]
    assert report.report.forbidden_used == ["ins-005", "ins-004"]
    assert report.accuracy == pytest.approx(1 / 3)
    by_id = {finding.term_id: finding for finding in report.terms}
    assert [f.term_id for f in report.terms] == ["ins-001", "ins-005", "ins-004"]
    assert by_id["ins-001"].status == "hit"
    assert by_id["ins-001"].forbidden_variant is None
    assert by_id["ins-005"].status == "missed"
    assert by_id["ins-005"].forbidden_variant == "ค่าพรีเมียม"
    assert by_id["ins-004"].forbidden_variant == "นโยบาย"
    # Positions point into the normalized source segment the term was found in.
    assert (by_id["ins-004"].segment, by_id["ins-004"].start, by_id["ins-004"].end) == (1, 10, 16)
    assert by_id["ins-001"].target_term == "ผู้เอาประกันภัย"


def test_th_en_hit_missed_and_forbidden(glossary: InMemoryGlossaryRepository) -> None:
    report = check_pair(
        "ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัยตามกรมธรรม์",
        "The insured must pay the premium under the policy.",
        "th",
        "en",
        glossary,
    )
    assert report.lang_pair == "th-TH->en-GB"
    assert set(report.report.hit) == {"ins-001~rev", "ins-005~rev", "ins-004~rev"}
    assert report.report.missed == []
    assert report.accuracy == 1.0

    missed = check_pair("โปรดอ่านกรมธรรม์ของท่าน", "Please read your contract.", "th", "en", glossary)
    assert missed.report.missed == ["ins-004~rev"]
    assert missed.terms[0].status == "missed"


def test_th_en_forbidden_variant(glossary_terms: list[GlossaryTerm]) -> None:
    term = GlossaryTerm(
        term_id="x",
        source_lang="th",
        target_lang="en",
        domain="insurance",
        source_term="กรมธรรม์",
        target_term="policy",
        forbidden_variants=["contract"],
    )
    report = check_pair(
        "โปรดอ่านกรมธรรม์", "Read your contract.", "th", "en", InMemoryGlossaryRepository([term])
    )
    assert report.report.missed == ["x"]
    assert report.terms[0].forbidden_variant == "contract"


def test_thai_text_is_matched_after_normalization(glossary: InMemoryGlossaryRepository) -> None:
    decomposed_sum_insured = "จ" + DECOMPOSED_SARA_AM + "นวนเงินเอาประกันภัย"
    # Thai target typed with a decomposed sara am still hits the approved term (en->th) ...
    target = check_pair("The sum insured is fixed.", decomposed_sum_insured, "en", "th", glossary)
    assert target.report.hit == ["ins-009"]
    # ... and a Thai source typed that way still finds the term (th->en), inside a compound.
    source = check_pair(
        "ตาม" + decomposed_sum_insured + "ที่ระบุ", "The sum insured stated.", "th", "en", glossary
    )
    assert source.report.hit == ["ins-009~rev"]


def test_approved_term_containing_a_banned_variant_is_not_flagged(
    glossary: InMemoryGlossaryRepository,
) -> None:
    report = check_pair("The policyholder signs.", "ผู้ถือกรมธรรม์ลงนาม", "en", "th", glossary)
    assert report.report.hit == ["ins-003"]  # "policy" inside "policyholder" is not claimed
    assert report.report.forbidden_used == []


def test_no_terms_in_source_has_no_accuracy(glossary: InMemoryGlossaryRepository) -> None:
    report = check_pair("Hello there.", "สวัสดี", "en", "th", glossary)
    assert report.terms == []
    assert report.accuracy is None


def test_unknown_language_is_a_value_error(glossary: InMemoryGlossaryRepository) -> None:
    with pytest.raises(UnknownLanguageError):
        check_pair("policy", "x", "xx", "th", glossary)


def test_report_serializes_accuracy(glossary: InMemoryGlossaryRepository) -> None:
    report = check_pair("Read your policy.", "โปรดอ่านกรมธรรม์", "en", "th", glossary)
    data = report.model_dump()
    assert data["accuracy"] == 1.0
    assert data["report"] == {"hit": ["ins-004"], "missed": [], "forbidden_used": []}


class CountingGlossary(InMemoryGlossaryRepository):
    def __init__(self, terms: list[GlossaryTerm]) -> None:
        super().__init__(terms)
        self.queries: list[tuple[LangPair, str | None]] = []

    def terms_for(self, pair: LangPair, domain: str | None) -> list[GlossaryTerm]:
        self.queries.append((pair, domain))
        return super().terms_for(pair, domain)


def test_checker_queries_the_glossary_once_per_direction(
    glossary_terms: list[GlossaryTerm],
) -> None:
    glossary = CountingGlossary(glossary_terms + reverse_terms(glossary_terms))
    checker = TerminologyChecker(glossary)
    for source, target, source_lang, target_lang in [
        ("Read your policy.", "โปรดอ่านกรมธรรม์", "en", "th"),
        ("The insured pays.", "ผู้เอาประกันภัยชำระ", "en", "th"),
        ("โปรดอ่านกรมธรรม์", "Read your policy.", "th", "en"),
    ]:
        checker.check(
            TerminologyQaRequest(
                source_text=source,
                target_text=target,
                source_lang=source_lang,
                target_lang=target_lang,
            )
        )
    assert [str(pair) for pair, _ in glossary.queries] == ["en-GB->th-TH", "th-TH->en-GB"]


@pytest.mark.parametrize(
    ("source", "target", "source_lang", "target_lang"),
    [
        ("The insured must pay the premium.", "ผู้เอาประกันภัยต้องชำระค่าพรีเมียม", "en", "th"),
        ("Read your policy before you make a claim.", "โปรดอ่านนโยบายก่อนเคลม", "en", "th"),
        ("The policyholder names a beneficiary.", "ผู้ถือกรมธรรม์ระบุผู้รับประโยชน์", "en", "th"),
        ("ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัย", "The insured must pay the premium.", "th", "en"),
        ("โปรดอ่านกรมธรรม์ก่อนยื่นการเรียกร้องค่าสินไหมทดแทน", "Read your contract first.", "th", "en"),
    ],
)
def test_report_matches_the_pipeline_post_check(
    glossary: InMemoryGlossaryRepository,
    source: str,
    target: str,
    source_lang: str,
    target_lang: str,
) -> None:
    pipeline = TranslationPipeline(
        glossary=glossary,
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=FakeChatModel(reply=lambda _: target),
    )
    result = pipeline.translate(
        TranslationRequest(
            text=source, source_lang=source_lang, target_lang=target_lang, mode=Mode.GLOSSARY
        )
    )
    assert result.text == target
    report = check_pair(source, target, source_lang, target_lang, glossary)
    assert report.report == result.terms
    assert [f.term_id for f in report.terms] == [t.term_id for t in result.matched_terms]
    assert report.lang_pair == result.lang_pair
