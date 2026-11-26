"""Defined terms (PAR-172): found per profile, one rendering each, the glossary wins."""

import json
from pathlib import Path

import pytest

from parlance.config import PACKAGED_PROMPTS, PROJECT_ROOT
from parlance.document_context.defined_terms import (
    FORBIDDEN_PROPOSAL_WARNING,
    GLOSSARY_OVERRIDE_WARNING,
    DefinedTermsResolver,
    merge_renderings,
)
from parlance.glossary.importer import read_glossary_csv, reverse_terms
from parlance.models import DefinedTerm, GlossaryTerm, Usage
from parlance.profiles import get_profile
from tests.fakes import ScriptedChatModel

EN = get_profile("en")
TH = get_profile("th")
JA = get_profile("ja")
VI = get_profile("vi")
V02 = PROJECT_ROOT / "data" / "public" / "v0.2"


def _term(source: str, target: str, forbidden: list[str] | None = None) -> GlossaryTerm:
    return GlossaryTerm(
        term_id=f"t-{source}",
        source_lang="en",
        target_lang="th",
        domain="insurance",
        source_term=source,
        target_term=target,
        forbidden_variants=forbidden or [],
    )


# --- extraction, per profile ----------------------------------------------------------


@pytest.mark.parametrize(
    ("code", "text", "expected"),
    [
        (
            "en",
            'In this Act, "Insured" means the person named. "premium" includes any fee. '
            '"capital fund" (repealed). The ABC Company (the "Insurer") agrees.',
            ["Insured", "premium", "Insurer"],
        ),
        (
            "en",
            'a claim (referred to as the "insured\'s claim" below in this Article) and a risk '
            '(hereinafter referred to as "the Risk")',
            ["insured's claim", "the Risk"],
        ),
        (
            "th",
            "ในพระราชบัญญัตินี้ “ผู้เอาประกันภัย” หมายความว่า บุคคลที่ระบุ “เบี้ยประกันภัย” "
            "หมายความรวมถึงค่าธรรมเนียม “เงินกองทุน” (ยกเลิก) "
            "บริษัท เอ (ซึ่งต่อไปนี้เรียกว่า “ผู้รับประกันภัย”)",
            ["ผู้เอาประกันภัย", "เบี้ยประกันภัย", "ผู้รับประกันภัย"],
        ),
        (
            "ja",
            "この法律において「保険者」とは、保険給付を行う者をいう。"
            "損害の発生の可能性（以下この章において「危険」という。）",
            ["保険者", "危険"],
        ),
        (
            "vi",
            "Trong Luật này, các từ ngữ dưới đây được hiểu như sau: "
            "1. Bên mua bảo hiểm là tổ chức giao kết hợp đồng. "
            '"Doanh nghiệp" được hiểu là tổ chức kinh tế.',
            ["Bên mua bảo hiểm", "Doanh nghiệp"],
        ),
    ],
)
def test_each_profile_finds_its_definitions(code: str, text: str, expected: list[str]) -> None:
    assert get_profile(code).find_definitions(text) == expected


def test_a_term_defined_twice_is_found_once_in_first_order() -> None:
    text = '"Fund" means the fund. "Minister" means the minister. "fund" means again.'
    assert EN.find_definitions(text) == ["Fund", "Minister"]


def test_text_without_definitions_finds_nothing() -> None:
    assert EN.find_definitions('He said "hello" and left.') == []
    assert TH.find_definitions("ไม่มีคำนิยาม") == []


def _life_act_s05(direction: str) -> str:
    for line in (V02 / "test_set.jsonl").read_text(encoding="utf-8").splitlines():
        item = json.loads(line)
        if item["id"] == f"life-act-s05-{direction}":
            return str(item["source"])
    raise AssertionError("life-act-s05 not in v0.2")


def test_the_life_act_definitions_section_yields_its_defined_terms() -> None:
    english = EN.find_definitions(_life_act_s05("en-th"))
    thai = TH.find_definitions(_life_act_s05("th-en"))
    assert english == [
        "company",
        "head office",
        "undertaking the life insurance business",
        "life insurance agent",
        "life insurance broker",
        "Commission",
        "Fund",
        "competent officer",
        "Registrar",
        "Minister",
    ]
    assert "capital fund" not in english  # (repealed)
    assert len(thai) == len(english)
    assert thai[0] == "บริษัท"
    assert "เงินกองทุน" not in thai  # (ยกเลิก)


# --- renderings ------------------------------------------------------------------------


def test_merge_keeps_the_glossary_over_a_conflicting_proposal() -> None:
    terms, warnings = merge_renderings(
        ["Insured", "premium"],
        {"Insured": "ผู้เอาประกันภัย"},
        {"Insured": "ผู้ถูกประกัน", "premium": "เบี้ยประกันภัย"},
    )
    assert terms == [
        DefinedTerm(source_term="Insured", target_term="ผู้เอาประกันภัย", origin="glossary"),
        DefinedTerm(source_term="premium", target_term="เบี้ยประกันภัย", origin="proposed"),
    ]
    assert warnings == [GLOSSARY_OVERRIDE_WARNING.format(count=1)]


def test_merge_drops_a_forbidden_proposal() -> None:
    terms, warnings = merge_renderings(
        ["premium"], {}, {"premium": "ค่าพรีเมียม"}, forbidden=frozenset({"ค่าพรีเมียม"})
    )
    assert terms == []
    assert warnings == [FORBIDDEN_PROPOSAL_WARNING.format(count=1)]


DOCUMENT = (
    'Section 1 In this Act, "insured" means the person named in the policy. '
    '"Fund" means the Life Insurance Fund. "competent officer" means a person appointed.'
)


def test_a_glossary_term_is_not_proposed_and_the_rest_are() -> None:
    chat = ScriptedChatModel("[1] กองทุน\n[2] พนักงานเจ้าหน้าที่")
    result = DefinedTermsResolver(PACKAGED_PROMPTS).resolve(
        chat, DOCUMENT, EN, TH, [_term("insured", "ผู้เอาประกันภัย")]
    )
    assert result.terms == [
        DefinedTerm(source_term="insured", target_term="ผู้เอาประกันภัย", origin="glossary"),
        DefinedTerm(source_term="Fund", target_term="กองทุน", origin="proposed"),
        DefinedTerm(
            source_term="competent officer", target_term="พนักงานเจ้าหน้าที่", origin="proposed"
        ),
    ]
    [(system, user)] = chat.prompts
    assert "English to Thai" in system
    assert "[1] Fund\n[2] competent officer" in user
    assert "[3]" not in user
    assert '"Fund" means the Life Insurance Fund.' in user  # the defining text, for reference
    assert result.usage.input_tokens > 0
    assert not result.warnings


def test_a_proposal_that_is_a_forbidden_variant_is_dropped() -> None:
    chat = ScriptedChatModel("[1] ผู้ถูกประกัน\n[2] กองทุน\n[3] พนักงานเจ้าหน้าที่")
    result = DefinedTermsResolver(PACKAGED_PROMPTS).resolve(
        chat, DOCUMENT, EN, TH, [_term("policy", "กรมธรรม์", forbidden=["ผู้ถูกประกัน"])]
    )
    assert [t.source_term for t in result.terms] == ["Fund", "competent officer"]
    assert result.warnings == [FORBIDDEN_PROPOSAL_WARNING.format(count=1)]


def test_no_proposal_call_when_the_glossary_covers_every_term() -> None:
    chat = ScriptedChatModel("unused")
    glossary = [
        _term("insured", "ผู้เอาประกันภัย"),
        _term("fund", "กองทุน"),  # matched case-insensitively
        _term("competent officer", "พนักงานเจ้าหน้าที่"),
    ]
    result = DefinedTermsResolver(PACKAGED_PROMPTS).resolve(chat, DOCUMENT, EN, TH, glossary)
    assert [t.origin for t in result.terms] == ["glossary"] * 3
    assert result.terms[1].source_term == "Fund"
    assert chat.prompts == []
    assert result.usage == Usage()


@pytest.mark.parametrize("answer", ["[1] กองทุน", "no numbering at all"])
def test_an_unusable_proposal_keeps_glossary_terms_only_and_is_retried(answer: str) -> None:
    chat = ScriptedChatModel(answer)
    resolver = DefinedTermsResolver(PACKAGED_PROMPTS)
    glossary = [_term("insured", "ผู้เอาประกันภัย")]
    result = resolver.resolve(chat, DOCUMENT, EN, TH, glossary)
    assert [t.origin for t in result.terms] == ["glossary"]
    assert result.warnings == ["defined-term proposal unusable (numbering); glossary terms only"]
    resolver.resolve(chat, DOCUMENT, EN, TH, glossary)
    assert len(chat.prompts) == 2  # a failure is not cached


def test_without_a_chat_model_only_glossary_renderings_are_kept() -> None:
    result = DefinedTermsResolver(PACKAGED_PROMPTS).resolve(
        None, DOCUMENT, EN, TH, [_term("insured", "ผู้เอาประกันภัย")]
    )
    assert [t.source_term for t in result.terms] == ["insured"]
    assert result.found == ["insured", "Fund", "competent officer"]
    assert result.model is None


def test_the_same_document_is_resolved_once_and_a_hit_costs_nothing() -> None:
    chat = ScriptedChatModel("[1] ผู้เอาประกันภัย\n[2] กองทุน\n[3] พนักงานเจ้าหน้าที่")
    resolver = DefinedTermsResolver(PACKAGED_PROMPTS)
    first = resolver.resolve(chat, DOCUMENT, EN, TH, [])
    second = resolver.resolve(chat, DOCUMENT, EN, TH, [])
    assert len(chat.prompts) == 1
    assert second.terms == first.terms
    assert second.cached
    assert second.usage == Usage()
    resolver.resolve(chat, DOCUMENT, EN, TH, [_term("insured", "ผู้เอาประกันภัย")])
    assert len(chat.prompts) == 2  # another glossary is another key


def test_the_life_act_definitions_resolve_against_the_v02_glossary() -> None:
    glossary = read_glossary_csv(V02 / "glossary.csv")
    english_to_thai = [t for t in glossary if t.source_lang == "en"]
    thai_to_english = reverse_terms(english_to_thai)
    result = DefinedTermsResolver(PACKAGED_PROMPTS).resolve(
        None, _life_act_s05("en-th"), EN, TH, english_to_thai
    )
    assert {t.source_term: t.target_term for t in result.terms} == {
        "head office": "สำนักงานใหญ่",
        "life insurance agent": "ตัวแทนประกันชีวิต",
        "life insurance broker": "นายหน้าประกันชีวิต",
        "Registrar": "นายทะเบียน",
    }
    reverse = DefinedTermsResolver(PACKAGED_PROMPTS).resolve(
        None, _life_act_s05("th-en"), TH, EN, thai_to_english
    )
    assert {t.target_term for t in reverse.terms} >= {"life insurance agent", "Registrar"}


def test_japanese_terms_are_proposed_as_written(tmp_path: Path) -> None:
    text = "この法律において「保険者」とは、保険給付を行う者をいう。"
    chat = ScriptedChatModel("[1] 「insurer」")
    result = DefinedTermsResolver(PACKAGED_PROMPTS).resolve(chat, text, JA, EN, [])
    assert result.terms == [
        DefinedTerm(source_term="保険者", target_term="insurer", origin="proposed")
    ]
    assert VI.find_definitions(text) == []
