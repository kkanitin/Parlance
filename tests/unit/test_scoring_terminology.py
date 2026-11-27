"""L2 terminology: glossary adherence and consistency (PAR-192)."""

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


def test_adherence_equals_terminology_qa() -> None:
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
