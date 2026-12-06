"""L1 hard gates: facts, negation, identifiers and omission (PAR-191)."""

import json
import re
from typing import Any

import pytest

from parlance.config import PROJECT_ROOT
from parlance.profiles import LanguageProfile
from parlance.profiles.registry import available_languages, get_profile
from parlance.scoring.gates import GateInput, facts_gate, gate_input, negations, run_gates
from tests.scoring_fixtures import pairs_expecting

EN = get_profile("en")
TH = get_profile("th")
JA = get_profile("ja")
VI = get_profile("vi")


def _gates(pair: dict[str, Any]) -> GateInput:
    return gate_input(
        pair["source"],
        pair["translation"],
        get_profile(pair["source_lang"]),
        get_profile(pair["target_lang"]),
    )


@pytest.mark.parametrize("pair", pairs_expecting("gates"), ids=lambda p: p["id"])
def test_fixture_fails_the_right_gates(pair: dict[str, Any]) -> None:
    run = run_gates(_gates(pair))
    got = {result.gate: result.passed for result in run.document}
    assert {gate: got[gate] for gate in pair["expect"]["gates"]} == pair["expect"]["gates"]
    assert got["format"] is True  # no markup in these pairs (PAR-223)
    for gate, kinds in pair["expect"].get("gate_evidence", {}).items():
        result = next(r for r in run.document if r.gate == gate)
        assert sorted(e.kind for e in result.evidence) == sorted(kinds)


@pytest.mark.parametrize("pair", pairs_expecting("gates"), ids=lambda p: p["id"])
def test_unit_results_add_up_to_the_document(pair: dict[str, Any]) -> None:
    data = _gates(pair)
    run = run_gates(data)
    assert len(run.units) == len(data.units)
    for number, results in enumerate(run.units):
        for result in results:
            assert all(e.segment_index == number for e in result.evidence)
    for document in run.document:
        if document.passed is None:
            continue
        unit_evidence = [
            e for results in run.units for r in results if r.gate == document.gate
            for e in r.evidence
        ]  # fmt: skip
        attributed = [e for e in document.evidence if e.segment_index is not None]
        assert len(unit_evidence) == len(attributed)


def test_every_gate_is_critical() -> None:
    pair = next(p for p in pairs_expecting("gates") if p["id"] == "gates-changed-amount-th-en")
    run = run_gates(_gates(pair))
    assert all(result.severity == "critical" for result in run.document)


def test_a_fact_moved_to_the_next_sentence_is_not_missing() -> None:
    source = "The premium is 5,000 baht. It is payable within 30 days."
    target = "เบี้ยประกันภัยต้องชำระภายใน 30 วัน จำนวน 5,000 บาท"
    data = gate_input(source, target, EN, TH)
    facts = run_gates(data).document[0]
    assert facts.gate == "facts"
    assert facts.passed


def test_v0_3_references_pass_the_facts_gate() -> None:
    """oic-insurance-acts@0.3: no reference may fail, in either direction (PAR-224).

    It caught "14 April 2510 (1967)" (`life-act-s124-th-en`) as a year left unconverted.
    """
    path = PROJECT_ROOT / "data" / "public" / "v0.3" / "test_set.jsonl"
    failures = []
    for line in path.open(encoding="utf-8"):
        row = json.loads(line)
        data = gate_input(
            row["source"],
            row["reference"],
            get_profile(row["source_lang"]),
            get_profile(row["target_lang"]),
        )
        if facts_gate(data):
            failures.append(row["id"])
    assert failures == []


def test_a_document_issue_no_unit_shows_is_reported_for_the_document() -> None:
    pair = next(p for p in pairs_expecting("gates") if p["id"] == "gates-dropped-clause-th-en")
    facts = run_gates(_gates(pair)).document[0]
    assert [(e.kind, e.segment_index) for e in facts.evidence] == [("missing number", None)]


def test_a_split_artefact_alone_does_not_fail_the_omission_gate() -> None:
    # An omission candidate with no lost fact, in a translation of normal length.
    source = (
        "The insured must keep the policy in a safe place. The insurer may ask to see it. "
        "The insurer shall pay the sum insured within thirty days."
    )
    target = (
        "ผู้เอาประกันภัยต้องเก็บรักษากรมธรรม์ไว้ในที่ปลอดภัยและผู้รับประกันภัยอาจขอตรวจดูได้ตามสมควรทุกเมื่อ "
        "ผู้รับประกันภัยต้องจ่ายจำนวนเงินเอาประกันภัยภายในสามสิบวัน"
    )
    data = gate_input(source, target, EN, TH)
    omission = run_gates(data).document[3]
    assert omission.gate == "omission"
    assert data.alignment.length_flag is None
    assert omission.passed


def test_a_short_translation_fails_the_omission_gate_on_its_own() -> None:
    source = (
        "The insurer shall pay the sum insured within thirty days. The insured must notify "
        "the insurer of any change of address. This policy does not cover war."
    )
    data = gate_input(source, "ผู้รับประกันภัยต้องจ่าย", EN, TH)
    omission = run_gates(data).document[3]
    assert not omission.passed
    assert "short translation" in [e.kind for e in omission.evidence]


@pytest.mark.parametrize(
    ("profile", "text", "found"),
    [
        (EN, "This policy does not cover war.", ["not"]),
        (EN, "Policy No. 12345 covers war.", []),
        (EN, "Pay not more than 5,000 baht.", []),  # a bound, not a negation
        (EN, "Whether or not the insured pays.", []),
        (EN, "The insured can't claim.", ["n't"]),
        (TH, "กรมธรรม์นี้ไม่คุ้มครองความเสียหาย", ["ไม่"]),
        (TH, "ไม่ว่ากรณีใด ๆ", []),  # "regardless"
        (TH, "จ่ายไม่เกิน 5,000 บาท", []),  # a bound
        (TH, "ห้ามมิให้บุคคลใดกระทำการ", ["ห้าม", "มิให้"]),
        (JA, "保険者は、保険金を支払わなければならない。", []),  # "must pay"
        (JA, "保険者は、保険金を支払わない。", ["ない"]),
        (JA, "前条の規定に準ずる。", []),
        (JA, "必ず通知する。", []),
        (VI, "Hợp đồng này không bảo hiểm chiến tranh.", ["không"]),
        (VI, "bảo hiểm hàng không", []),  # aviation insurance
        (VI, "có được tuân theo hay không", []),
    ],
)
def test_negations(profile: LanguageProfile, text: str, found: list[str]) -> None:
    assert negations(text, profile) == found


@pytest.mark.parametrize(
    ("profile", "text"),
    [
        (EN, "The company fails to pay."),
        (EN, "at least 60 days"),
        (EN, "free from any obligation"),
        (TH, "ต้องปราศจากภาระผูกพัน"),
        (TH, "ไม่น้อยกว่าหกสิบวัน"),
        (JA, "不実の告知"),
        (VI, "trừ trường hợp"),
    ],
)
def test_words_that_render_a_negation_count_in_a_translation_only(
    profile: LanguageProfile, text: str
) -> None:
    assert negations(text, profile, translation=True)


@pytest.mark.parametrize("code", available_languages())
def test_every_profile_has_negations_and_references(code: str) -> None:
    profile = get_profile(code)
    patterns = profile.negations()
    assert patterns
    assert all(isinstance(pattern, re.Pattern) for pattern in patterns)
    assert profile.find_references("") == []


@pytest.mark.parametrize(
    ("profile", "text", "numbers"),
    [
        (EN, "under Section 5 and sections 66 and 67", ["5", "66", "67"]),
        (EN, "Articles 1 through 4", ["1", "4"]),
        (TH, "ตามมาตรา ๕ และมาตรา ๖๖", ["5", "66"]),
        (JA, "第五条及び第十二条", ["5", "12"]),
        (JA, "第一節から第四節まで", ["1", "4"]),
        (VI, "theo Điều 5 và 6", ["5", "6"]),
    ],
)
def test_clause_references(profile: LanguageProfile, text: str, numbers: list[str]) -> None:
    clauses = [fact for fact in profile.find_references(text) if fact.kind == "clause"]
    assert [value for fact in clauses for _name, value in fact.keys] == numbers


def test_latin_names_are_kept_words_in_thai_and_japanese_only() -> None:
    assert [f.text for f in TH.find_references("บริษัท ABC Insurance จำกัด")] == [
        "ABC",
        "Insurance",
    ]
    assert [f.text for f in JA.find_references("ABC保険株式会社")] == ["ABC"]
    assert [f for f in EN.find_references("ABC Insurance") if f.kind == "name"] == []
    assert [f for f in VI.find_references("Bảo Việt") if f.kind == "name"] == []


def test_references_leave_find_facts_unchanged() -> None:
    text = "ตามมาตรา 5 ของกรมธรรม์ ABC"
    assert {fact.kind for fact in TH.find_facts(text)} <= {"number", "id"}
