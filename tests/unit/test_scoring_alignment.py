"""Aligning a translation someone else made to its source (PAR-190)."""

import ast
from typing import Any

import pytest

from parlance.config import PROJECT_ROOT
from parlance.profiles.registry import available_languages, get_profile
from parlance.scoring.alignment import (
    Alignment,
    align,
    length_flag,
    scoring_units,
    split,
)
from tests.scoring_fixtures import pairs_expecting

EN = get_profile("en")
TH = get_profile("th")
SCORING_PACKAGE = PROJECT_ROOT / "src" / "parlance" / "scoring"

CLAUSE_EN = "The insurer shall pay the sum insured within thirty days."
NOTIFY_EN = "The insured must notify the insurer of any change of address."
WAR_EN = "This policy does not cover losses caused by war."
CLAUSE_TH = "ผู้รับประกันภัยต้องจ่ายจำนวนเงินเอาประกันภัยภายในสามสิบวัน"
NOTIFY_TH = "ผู้เอาประกันภัยต้องแจ้งการเปลี่ยนที่อยู่ให้ผู้รับประกันภัยทราบ"
WAR_TH = "กรมธรรม์นี้ไม่คุ้มครองความเสียหายที่เกิดจากสงคราม"


def _align(pair: dict[str, Any]) -> Alignment:
    return align(
        pair["source"],
        pair["translation"],
        get_profile(pair["source_lang"]),
        get_profile(pair["target_lang"]),
    )


def _assert_covers_every_sentence(alignment: Alignment) -> None:
    sources = [i for group in alignment.groups for i in group.source_indices]
    targets = [j for group in alignment.groups for j in group.target_indices]
    assert sources == list(range(len(alignment.source)))
    assert targets == list(range(len(alignment.target)))
    assert all(group.source_indices for group in alignment.groups)


@pytest.mark.parametrize("pair", pairs_expecting("alignment"), ids=lambda p: p["id"])
def test_fixture_alignment(pair: dict[str, Any]) -> None:
    alignment = _align(pair)
    expect = pair["expect"]["alignment"]
    _assert_covers_every_sentence(alignment)
    omitted = [i for group in alignment.groups if group.omitted for i in group.source_indices]
    if "omitted_source" in expect:
        assert omitted == expect["omitted_source"]
    if "omitted_count" in expect:  # a drop the lengths alone cannot place exactly
        assert len(omitted) == expect["omitted_count"]
    if "groups" in expect:
        got = [[list(g.source_indices), list(g.target_indices)] for g in alignment.groups]
        assert got == expect["groups"]


def test_thai_text_with_no_spaces_is_split_and_aligned() -> None:
    pair = next(p for p in pairs_expecting("alignment") if p["id"] == "align-thai-no-spaces")
    alignment = _align(pair)
    # crfcut keeps it one sentence; both English sentences align to it, none is lost.
    assert len(alignment.source) == 1
    assert [g.target_indices for g in alignment.groups] == [(0, 1)]


def test_a_correct_translation_aligns_one_to_one() -> None:
    alignment = align(
        f"{CLAUSE_EN} {NOTIFY_EN} {WAR_EN}", f"{CLAUSE_TH} {NOTIFY_TH} {WAR_TH}", EN, TH
    )
    assert [(g.source_indices, g.target_indices) for g in alignment.groups] == [
        ((0,), (0,)),
        ((1,), (1,)),
        ((2,), (2,)),
    ]
    assert alignment.length_flag is None
    assert all(group.length_flag is None for group in alignment.groups)


def test_target_text_with_no_source_joins_a_neighbouring_group() -> None:
    added = "ทั้งนี้ตามเงื่อนไขที่ระบุไว้ในตารางกรมธรรม์ทุกประการโดยไม่มีข้อยกเว้นใดๆ"
    alignment = align(f"{CLAUSE_EN} {WAR_EN}", f"{CLAUSE_TH} {added} {WAR_TH}", EN, TH)
    _assert_covers_every_sentence(alignment)
    assert len(alignment.groups) == 2  # no group without source sentences


def test_paragraphs_are_anchors_when_both_sides_have_the_same_number() -> None:
    alignment = align(f"{CLAUSE_EN}\n\n{NOTIFY_EN} {WAR_EN}", f"{CLAUSE_TH}\n\n{WAR_TH}", EN, TH)
    assert set(alignment.block_flags) == {0, 1}
    # The first paragraph cannot lend its sentence: the drop is found in the second.
    omitted = [g.source_indices for g in alignment.groups if g.omitted]
    assert omitted in ([(1,)], [(2,)])
    assert alignment.groups[0].source_indices == (0,)
    assert alignment.groups[0].target_indices == (0,)


def test_facts_anchor_the_alignment() -> None:
    # Two sentences of the same length; only the second is translated. Lengths alone
    # cannot say which one was dropped; the amounts and the date can.
    source = (
        "The deductible of 5,000 baht applies to each claim made under this policy. "
        "The premium of 7,500 baht is payable on 1 April 2026 at the latest."
    )
    target = "เบี้ยประกันภัยจำนวน 7,500 บาท ต้องชำระภายในวันที่ 1 เมษายน พ.ศ. 2569 เป็นอย่างช้า"
    alignment = align(source, target, EN, TH)
    assert [g.source_indices for g in alignment.groups] == [(0,), (1,)]
    assert alignment.groups[0].omitted
    assert alignment.groups[1].target_indices == tuple(range(len(alignment.target)))


def test_empty_translation_omits_every_sentence() -> None:
    alignment = align(f"{CLAUSE_EN} {WAR_EN}", " ", EN, TH)
    assert all(group.omitted for group in alignment.groups)
    assert alignment.length_flag == "short"


@pytest.mark.parametrize(
    ("source_length", "target_length", "flag"),
    [(100, 76, None), (100, 160, "long"), (100, 20, "short"), (10, 0, None)],
)
def test_length_flags_use_the_output_check_bounds(
    source_length: int, target_length: int, flag: str | None
) -> None:
    # en -> th: 100 source characters need 76 (relative_length 0.76).
    assert length_flag(source_length, target_length, EN, TH) == flag


def test_scoring_units_follow_the_translation_without_a_reference() -> None:
    alignment = align(f"{CLAUSE_EN} {NOTIFY_EN}", f"{CLAUSE_TH} {NOTIFY_TH}", EN, TH)
    units = scoring_units(alignment)
    assert [(u.source_indices, u.target_indices, u.reference_indices) for u in units] == [
        ((0,), (0,), ()),
        ((1,), (1,), ()),
    ]


def test_scoring_units_merge_where_the_reference_groups_differently() -> None:
    source = f"{CLAUSE_EN} {NOTIFY_EN} {WAR_EN}"
    translation = align(source, f"{CLAUSE_TH} {NOTIFY_TH} {WAR_TH}", EN, TH)
    merged_reference = f"{CLAUSE_TH} และ{NOTIFY_TH} {WAR_TH}"
    reference = align(source, merged_reference, EN, TH)
    assert [g.source_indices for g in reference.groups] == [(0, 1), (2,)]
    units = scoring_units(translation, reference)
    assert [(u.source_indices, u.target_indices, u.reference_indices) for u in units] == [
        ((0, 1), (0, 1), (0,)),
        ((2,), (2,), (1,)),
    ]
    assert [u.groups for u in units] == [(0, 1), (2,)]


def test_split_matches_the_pipeline() -> None:
    sentences = split(f"{CLAUSE_EN} {NOTIFY_EN}\n\n{WAR_EN}", EN)
    assert [(s.index, s.block_index) for s in sentences] == [(0, 0), (1, 0), (2, 1)]


def _language_literals(node: ast.AST) -> list[str]:
    codes = set(available_languages())
    return [
        child.value
        for child in ast.walk(node)
        if isinstance(child, ast.Constant)
        and isinstance(child.value, str)
        and child.value.split("-")[0] in codes
    ]


def test_scoring_never_branches_on_a_language_code() -> None:
    """ADR 0004: language behaviour lives in profiles, not in `if lang == "th"`."""
    offenders: list[str] = []
    for path in sorted(SCORING_PACKAGE.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        offenders.extend(
            f"{path.name}:{node.lineno}"
            for node in ast.walk(tree)
            if isinstance(node, ast.Compare | ast.Match) and _language_literals(node)
        )
    assert offenders == []
