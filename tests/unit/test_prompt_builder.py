from pathlib import Path

import pytest

from parlance.models import GlossaryTerm, Segment, TranslationMemoryMatch
from parlance.pipeline.prompt_builder import (
    PromptBuilder,
    PromptTemplate,
    PromptTemplateError,
    parse_numbered_output,
)
from parlance.profiles import get_profile, resolve_register

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"
EN, TH = get_profile("en"), get_profile("th")


@pytest.fixture
def builder() -> PromptBuilder:
    return PromptBuilder(PROMPTS_DIR)


def _segments(*texts: str) -> list[Segment]:
    return [Segment(index=i, text=t) for i, t in enumerate(texts)]


def test_plain_prompt_has_no_optional_sections(builder: PromptBuilder) -> None:
    prompt = builder.build(_segments("Your premium is due."), EN, TH, "en-GB", "th-TH")
    assert "from English to Thai" in prompt.system
    assert "[1] Your premium is due." in prompt.user
    for marker in ("terminology", "Register:", "Preceding text", "Domain:", "Approved"):
        assert marker not in prompt.user
    assert prompt.template_id.startswith("translate.v1@")


def test_glossary_section_lists_terms_and_forbidden_variants(
    builder: PromptBuilder, glossary_terms: list[GlossaryTerm]
) -> None:
    deductible = next(t for t in glossary_terms if t.term_id == "ins-008")
    prompt = builder.build(
        _segments("The deductible applies."), EN, TH, "en-GB", "th-TH", glossary=[deductible]
    )
    assert "- deductible → ความเสียหายส่วนแรก (forbidden: ค่าลดหย่อน)" in prompt.user
    # Glossary comes before the segments so the model reads constraints first.
    assert prompt.user.index("Required terminology") < prompt.user.index("[1]")


def test_full_prompt_includes_every_context_feature(
    builder: PromptBuilder, glossary_terms: list[GlossaryTerm]
) -> None:
    prompt = builder.build(
        _segments("We have received your claim.", "We will reply soon."),
        EN,
        TH,
        "en-GB",
        "th-TH",
        domain="insurance",
        glossary=glossary_terms[:2],
        register=resolve_register(TH, "polite_spoken_female"),
        context_before="Dear Ms Smith,",
        memory=[TranslationMemoryMatch(source_text="Thank you.", target_text="ขอบคุณค่ะ", score=0.9)],
    )
    user = prompt.user
    assert "Domain: insurance" in user
    assert "Register:" in user
    assert "ค่ะ" in user
    assert "<<<\nDear Ms Smith,\n>>>" in user
    assert "- Thank you.\n  → ขอบคุณค่ะ" in user
    assert "[1] We have received your claim.\n[2] We will reply soon." in user


def test_segment_newlines_are_flattened(builder: PromptBuilder) -> None:
    prompt = builder.build(_segments("Line one\nline two"), EN, TH, "en-GB", "th-TH")
    assert "[1] Line one line two" in prompt.user


def test_blank_context_is_omitted(builder: PromptBuilder) -> None:
    prompt = builder.build(_segments("x"), EN, TH, "en-GB", "th-TH", context_before="   ")
    assert "Preceding text" not in prompt.user


def test_template_id_changes_when_template_changes(tmp_path: Path) -> None:
    body = "<!-- section: system -->\nS $source_name\n<!-- section: user -->\nU\n"
    path = tmp_path / "t.v1.md"
    path.write_text(body, encoding="utf-8")
    first = PromptTemplate(path).template_id
    path.write_text(body + "extra\n", encoding="utf-8")
    assert PromptTemplate(path).template_id != first


def test_missing_sections_and_files_are_errors(tmp_path: Path) -> None:
    path = tmp_path / "bad.v1.md"
    path.write_text("<!-- section: system -->\nonly system\n", encoding="utf-8")
    with pytest.raises(PromptTemplateError, match="missing sections"):
        PromptTemplate(path)
    with pytest.raises(PromptTemplateError, match="not found"):
        PromptTemplate(tmp_path / "nope.v1.md")


def test_parse_numbered_output() -> None:
    assert parse_numbered_output("[1] หนึ่ง\n[2] สอง", 2) == ["หนึ่ง", "สอง"]
    assert parse_numbered_output("[1] wrapped\nline\n[2] b", 2) == ["wrapped line", "b"]
    assert parse_numbered_output("[1] only one", 2) is None
    assert parse_numbered_output("no numbers at all", 1) is None


@pytest.mark.parametrize(
    ("register_domain", "wording"),
    [("insurance", "as in insurance policy wording"), (None, None), ("general", None)],
)
def test_register_wording_follows_register_domain(
    builder: PromptBuilder, register_domain: str | None, wording: str | None
) -> None:
    prompt = builder.build(
        _segments("x"),
        TH,
        EN,
        "th-TH",
        "en-GB",
        register=resolve_register(EN, None),
        register_domain=register_domain,
    )
    if wording:
        assert f"Register: Use formal, precise English {wording}." in prompt.user
    else:
        assert "Register: Use formal, precise English.\n" in prompt.user + "\n"
        assert "insurance" not in prompt.user
