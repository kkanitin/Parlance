"""Every caller of the post-check blanks longer glossary terms (PAR-72).

In the smoke glossary "policy" → กรมธรรม์ sits inside "policyholder" → ผู้ถือกรมธรรม์.
An output that only says ผู้ถือกรมธรรม์ has not translated "policy", so each path that
checks terms (pipeline, segment signals, eval, terminology QA and its page) must report
it missed. Each test fails if its caller stops passing the direction's glossary.
"""

from pathlib import Path

from fastapi.testclient import TestClient

from parlance.api.app import app
from parlance.api.dependencies import get_glossary
from parlance.eval.dataset import EvalItem
from parlance.eval.runner import run_eval
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import DefinedTerm, GlossaryTerm, Mode, TranslationRequest
from parlance.pipeline.runner import TranslationPipeline
from parlance.profiles import get_profile
from parlance.prompt_template import PromptBuilder
from parlance.terminology_qa.check import check_pair
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from parlance.ui.highlight import mark_pair
from tests.fakes import FakeChatModel

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"
SOURCE = "Read your policy."
POLICYHOLDER_ONLY = "อ่านผู้ถือกรมธรรม์ของท่าน"  # "policyholder", not "policy"


def _pipeline(terms: list[GlossaryTerm]) -> TranslationPipeline:
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository(terms + reverse_terms(terms)),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=FakeChatModel(reply=lambda _: POLICYHOLDER_ONLY),
    )


def test_pipeline_and_segment_signals(glossary_terms: list[GlossaryTerm]) -> None:
    result = _pipeline(glossary_terms).translate(
        TranslationRequest(text=SOURCE, source_lang="en", target_lang="th", mode=Mode.GLOSSARY)
    )
    assert result.terms.hit == []
    assert result.terms.missed == ["ins-004"]
    [signal] = result.segment_signals
    assert signal.terms is not None
    assert signal.terms.missed == ["ins-004"]


def test_defined_terms_check(glossary_terms: list[GlossaryTerm]) -> None:
    # PAR-173: "policy" defined with the glossary's rendering is still missed when the
    # output only has the longer glossary term ผู้ถือกรมธรรม์.
    result = _pipeline(glossary_terms).translate(
        TranslationRequest(
            text=SOURCE,
            source_lang="en",
            target_lang="th",
            features=["glossary", "defined_terms"],
            defined_terms=[
                DefinedTerm(source_term="policy", target_term="กรมธรรม์", origin="glossary")
            ],
        )
    )
    assert result.defined_terms is not None
    assert result.defined_terms.missed == ["policy"]


def test_eval(glossary_terms: list[GlossaryTerm]) -> None:
    pipeline = _pipeline(glossary_terms)
    item = EvalItem(
        id="nested-1",
        source_lang="en",
        target_lang="th",
        domain="insurance",
        doc_id="NESTED",
        source=SOURCE,
        reference="อ่านกรมธรรม์ของท่าน",
        expected_terms=["ins-004"],
        origin="synthetic",
    )
    [result] = run_eval([item], [Mode.GLOSSARY], pipeline.translate, glossary_terms)
    assert result.expected_terms.missed == ["ins-004"]


def test_terminology_qa_and_its_marks(glossary_terms: list[GlossaryTerm]) -> None:
    glossary = InMemoryGlossaryRepository(glossary_terms + reverse_terms(glossary_terms))
    report = check_pair(SOURCE, POLICYHOLDER_ONLY, "en", "th", glossary)
    assert report.report.missed == ["ins-004"]
    assert report.containing_targets == ["ผู้ถือกรมธรรม์"]
    assert "containing_targets" not in report.model_dump(mode="json")  # JSON unchanged

    marked = mark_pair(report, SOURCE, POLICYHOLDER_ONLY, get_profile("en"), get_profile("th"))
    assert [p.text for p in marked.target.pieces if p.mark] == []
    assert [f.term_id for f in marked.missing] == ["ins-004"]


def test_marks_skip_only_the_occurrence_inside_the_longer_term(
    glossary_terms: list[GlossaryTerm],
) -> None:
    glossary = InMemoryGlossaryRepository(glossary_terms + reverse_terms(glossary_terms))
    target = "ผู้ถือกรมธรรม์อ่านกรมธรรม์"  # "policyholder" and, on its own, "policy"
    report = check_pair(SOURCE, target, "en", "th", glossary)
    assert report.report.hit == ["ins-004"]
    marked = mark_pair(report, SOURCE, target, get_profile("en"), get_profile("th"))
    assert [(p.mark, p.text) for p in marked.target.pieces if p.mark] == [("found", "กรมธรรม์")]
    assert marked.target.pieces[-1].text == "กรมธรรม์"  # the standalone one, not the first


def test_a_term_is_marked_where_the_text_writes_its_digits_in_another_script() -> None:
    act = GlossaryTerm(
        term_id="act",
        source_lang="en",
        target_lang="th",
        domain="insurance",
        source_term="the Act",
        target_term="พ.ร.บ. พ.ศ. 2535",
    )
    source, target = "Under the Act.", "ตาม พ.ร.บ. พ.ศ. ๒๕๓๕"
    report = check_pair(source, target, "en", "th", InMemoryGlossaryRepository([act]))
    assert report.report.hit == ["act"]
    marked = mark_pair(report, source, target, get_profile("en"), get_profile("th"))
    assert [(p.mark, p.text) for p in marked.target.pieces if p.mark] == [
        ("found", "พ.ร.บ. พ.ศ. ๒๕๓๕")
    ]


def test_qa_api_reports_the_term_missed(glossary_terms: list[GlossaryTerm]) -> None:
    glossary = InMemoryGlossaryRepository(glossary_terms + reverse_terms(glossary_terms))
    app.dependency_overrides[get_glossary] = lambda: glossary
    try:
        response = TestClient(app).post(
            "/qa",
            json={
                "source_text": SOURCE,
                "target_text": POLICYHOLDER_ONLY,
                "source_lang": "en",
                "target_lang": "th",
            },
        )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    assert response.json()["report"]["missed"] == ["ins-004"]
