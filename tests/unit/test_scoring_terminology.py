"""L2 terminology: glossary adherence and consistency (PAR-192, PAR-225)."""

from typing import Any

import pytest

from parlance.config import DEFAULT_TERMINOLOGY_WEIGHTS
from parlance.glossary.consistency import renderings_used
from parlance.models import LangPair
from parlance.profiles import LanguageProfile
from parlance.profiles.registry import get_profile
from parlance.scoring.alignment import align, scoring_units
from parlance.scoring.models import InlineTerm
from parlance.scoring.terminology import (
    NO_LABELLED_TERM,
    NO_REPEATED_TERM,
    NO_SEGMENT_TERM,
    NO_TERM,
    TerminologyScores,
    combine,
    inline_repository,
    score_terminology,
)
from parlance.terminology_qa.check import check_pair
from tests.scoring_fixtures import pairs_expecting

EN = get_profile("en")
TH = get_profile("th")
JA = get_profile("ja")


def _pair(source: LanguageProfile, target: LanguageProfile) -> LangPair:
    return LangPair(
        source_lang=source.code,
        target_lang=target.code,
        source_locale=source.default_locale,
        target_locale=target.default_locale,
    )


def _score(
    source_text: str,
    target_text: str,
    terms: list[InlineTerm],
    source: LanguageProfile = EN,
    target: LanguageProfile = TH,
    *,
    labels: list[str] | None = None,
) -> TerminologyScores:
    alignment = align(source_text, target_text, source, target)
    units = [
        (
            [alignment.source[i].text for i in unit.source_indices],
            target.sentence_separator.join(alignment.target[j].text for j in unit.target_indices),
        )
        for unit in scoring_units(alignment)
    ]
    return score_terminology(
        source_text=source_text,
        target_text=target_text,
        units=units,
        pair=_pair(source, target),
        domain="inline",
        glossary=inline_repository(terms, source, target),
        source=source,
        target=target,
        weights=DEFAULT_TERMINOLOGY_WEIGHTS,
        labels=labels,
    )


INSURED = InlineTerm(
    source_term="insured", target_term="ผู้เอาประกันภัย", forbidden_variants=["ผู้ถูกประกัน"]
)
PREMIUM = InlineTerm(source_term="premium", target_term="เบี้ยประกันภัย")


@pytest.mark.parametrize("pair", pairs_expecting("terminology"), ids=lambda p: p["id"])
def test_fixture_terminology(pair: dict[str, Any]) -> None:
    scores = _score(
        pair["source"],
        pair["translation"],
        [InlineTerm(**term) for term in pair["glossary"]],
        get_profile(pair["source_lang"]),
        get_profile(pair["target_lang"]),
    )
    expect = pair["expect"]["terminology"]
    assert scores.adherence.score == expect["adherence"]
    assert scores.consistency.score == expect["consistency"]


def test_adherence_equals_terminology_qa_without_nested_terms() -> None:
    source = "The insured must pay the premium. The insured may cancel the policy."
    target = "ผู้เอาประกันภัยต้องชำระเบี้ย ผู้เอาประกันภัยอาจยกเลิกกรมธรรม์ได้"
    scores = _score(source, target, [INSURED, PREMIUM])
    report = check_pair(
        source, target, "en", "th", inline_repository([INSURED, PREMIUM], EN, TH), domain="inline"
    )
    assert report.accuracy == 0.5
    assert scores.adherence.score == 100.0 * report.accuracy
    assert (scores.hit_terms, scores.expected_terms) == (1, 2)


def test_nested_terms_behave_as_in_the_term_check() -> None:
    # 被保険者 (insured) contains 保険者 (insurer): it is not a hit for the insurer.
    terms = [
        InlineTerm(source_term="insured", target_term="被保険者"),
        InlineTerm(source_term="insurer", target_term="保険者"),
    ]
    scores = _score("The insurer pays the insured.", "被保険者に支払う。", terms, EN, JA)
    assert scores.adherence.score == 50.0
    assert scores.units[0].score == 50.0


def test_no_glossary_term_means_none_with_a_reason() -> None:
    scores = _score("The policy lapses.", "กรมธรรม์สิ้นผลบังคับ", [INSURED])
    assert scores.document.score is None
    assert scores.document.reason == NO_TERM
    assert scores.adherence.reason == NO_TERM
    assert scores.units[0].reason == NO_SEGMENT_TERM


def test_one_term_rendered_two_ways_is_inconsistent() -> None:
    source = "The insured must pay the premium. The insured may cancel the policy."
    target = "ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัย ผู้ถูกประกันอาจยกเลิกกรมธรรม์ได้"
    scores = _score(source, target, [INSURED, PREMIUM])
    assert scores.consistency.score == 0.0  # the only repeated term, rendered two ways
    assert scores.adherence.score == 100.0  # every term was found at least once
    assert scores.document.score == pytest.approx(70.0)  # 0.7 x 100 + 0.3 x 0


def test_consistency_needs_a_term_in_two_segments() -> None:
    scores = _score("The insured must pay.", "ผู้เอาประกันภัยต้องชำระ", [INSURED])
    assert scores.consistency.reason == NO_REPEATED_TERM
    assert scores.document.score == scores.adherence.score == 100.0


def test_combine_spreads_a_missing_weight() -> None:
    weights = {"adherence": 0.7, "consistency": 0.3}
    assert combine({"adherence": 80.0, "consistency": None}, weights) == 80.0
    assert combine({"adherence": 80.0, "consistency": 50.0}, weights) == pytest.approx(71.0)
    assert combine({"adherence": 80.0, "consistency": 50.0}, {"adherence": 0.0,
                   "consistency": 0.0}) == 65.0  # fmt: skip


def test_renderings_used_counts_a_span_for_its_longest_candidate() -> None:
    # 被保険者 contains 保険者: one rendering, not two.
    assert renderings_used("被保険者は被保険者である。", ["保険者", "被保険者"], JA) == ["被保険者"]
    assert renderings_used("被保険者と保険者", ["保険者", "被保険者"], JA) == ["被保険者", "保険者"]


OFFICE = InlineTerm(source_term="office", target_term="สำนักงาน")


def test_labels_replace_the_glossary_match() -> None:
    # The matcher finds "office" inside "officers"; the item is labelled with the premium only.
    source = "The officers collect the premium."
    target = "เจ้าหน้าที่เก็บเบี้ยประกันภัย"
    terms = [OFFICE, PREMIUM]  # inline-1, inline-2
    assert _score(source, target, terms).adherence.score == 50.0  # no labels: matched
    scores = _score(source, target, terms, labels=["inline-2"])
    assert scores.adherence.score == scores.units[0].score == 100.0
    assert (scores.hit_terms, scores.expected_terms) == (1, 1)
    assert scores.warnings == []


def test_an_empty_label_list_means_no_term() -> None:
    scores = _score("The officers collect the premium.", "เจ้าหน้าที่เก็บเบี้ย", [OFFICE], labels=[])
    assert scores.document.score is None
    assert scores.adherence.reason == NO_LABELLED_TERM
    assert scores.units[0].reason == NO_SEGMENT_TERM


def test_a_label_not_in_the_glossary_is_left_out_with_a_warning() -> None:
    scores = _score(
        "The insured must pay.", "ผู้เอาประกันภัยต้องชำระ", [INSURED], labels=["inline-1", "pub-404"]
    )
    assert scores.adherence.score == 100.0
    assert scores.expected_terms == 1
    assert len(scores.warnings) == 1
    assert "pub-404" in scores.warnings[0]


def test_consistency_counts_only_the_labelled_terms() -> None:
    source = "The insured must pay the premium. The insured may cancel the premium."
    target = "ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัย ผู้ถูกประกันอาจยกเลิกเบี้ยประกันภัยได้"
    assert _score(source, target, [INSURED, PREMIUM]).consistency.score == 50.0
    labelled = _score(source, target, [INSURED, PREMIUM], labels=["inline-2"])
    assert labelled.consistency.score == 100.0


AGENT = InlineTerm(source_term="life insurance agent", target_term="ตัวแทนประกันชีวิต")
AGENT_LICENSE = InlineTerm(
    source_term="life insurance agent license", target_term="ใบอนุญาตเป็นตัวแทนประกันชีวิต"
)


def test_a_longer_term_the_source_lacks_renders_the_shorter_one() -> None:
    # The source has no "life insurance agent license", so the output's licence span
    # renders "life insurance agent" (life-act-s77, PAR-225).
    source = "The licenses to be a life insurance agent are valid for one year."
    target = "ใบอนุญาตเป็นตัวแทนประกันชีวิตมีอายุหนึ่งปี"
    scores = _score(source, target, [AGENT, AGENT_LICENSE])
    assert scores.adherence.score == scores.units[0].score == 100.0
    # The term check, which blanks every longer glossary term, misses it.
    report = check_pair(
        source,
        target,
        "en",
        "th",
        inline_repository([AGENT, AGENT_LICENSE], EN, TH),
        domain="inline",
    )
    assert report.accuracy == 0.0


def test_a_longer_term_the_source_has_still_takes_its_span() -> None:
    source = "The life insurance agent license is issued to a life insurance agent."
    target = "ใบอนุญาตเป็นตัวแทนประกันชีวิตออกให้แก่ผู้ขอ"
    scores = _score(source, target, [AGENT, AGENT_LICENSE])
    assert scores.adherence.score == 50.0  # the licence is hit, the agent alone is not


def test_a_source_typo_that_breaks_the_longer_term_leaves_the_shorter_one_a_hit() -> None:
    # "Commissionshall" stops "Office of Insurance Commission" matching (life-act-s115-i03).
    terms = [
        OFFICE,
        InlineTerm(source_term="Office of Insurance Commission", target_term="สำนักงานคณะกรรมการ"),
    ]
    scores = _score(
        "the Office of Insurance Commissionshall be deemed the injured party.",
        "ให้สำนักงานคณะกรรมการเป็นผู้เสียหาย",
        terms,
    )
    assert scores.adherence.score == 100.0


def test_a_longer_target_of_another_concept_is_still_not_a_hit() -> None:
    # "insured" does not contain "insurer": 被保険者 in the output is not the insurer,
    # whether or not the source has "insured".
    terms = [
        InlineTerm(source_term="insured", target_term="被保険者"),
        InlineTerm(source_term="insurer", target_term="保険者"),
    ]
    scores = _score("The insurer pays.", "被保険者に支払う。", terms, EN, JA)
    assert scores.adherence.score == 0.0
