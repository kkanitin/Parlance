"""L4 MQM score from critique.v2 annotations (PAR-194)."""

import json
import re
from typing import Any

import pytest

from parlance.config import DEFAULT_MQM_SEVERITY_WEIGHTS, PACKAGED_PROMPTS
from parlance.models import MqmError, SegmentSignals
from parlance.profiles.registry import available_languages, get_profile
from parlance.refine.critic import (
    CRITIQUE_FAILED_WARNING,
    DROPPED_ANNOTATIONS_WARNING,
    MqmCritic,
    parse_critique,
)
from parlance.scoring.mqm import (
    CRITIQUE_FAILED,
    NO_TRANSLATION,
    mqm_score,
    penalty,
    score_mqm,
    target_words,
)
from tests.fakes import ScriptedChatModel

EN, TH, JA = get_profile("en"), get_profile("th"), get_profile("ja")
WEIGHTS = DEFAULT_MQM_SEVERITY_WEIGHTS
PAIRS = [
    ("ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัย", "The insured must pay the premium."),
    ("กรมธรรม์นี้ไม่คุ้มครองสงคราม", "This policy does not cover war."),
]


def _answer(*segments: list[dict[str, Any]]) -> str:
    return json.dumps(
        {"segments": [{"n": n, "errors": errors} for n, errors in enumerate(segments, 1)]}
    )


def _error(span: str, category: str, severity: str, subtype: str | None = None) -> dict[str, Any]:
    error = {"span": span, "category": category, "severity": severity, "explanation": "why"}
    if subtype is not None:
        error["subtype"] = subtype
    return error


def _critic(answer: str) -> MqmCritic:
    return MqmCritic(ScriptedChatModel(answer, name="fake/critic"), PACKAGED_PROMPTS, "v2")


def _critique(answer: str) -> Any:
    return _critic(answer).critique(PAIRS, TH, EN, "th-TH", "en-GB")


def test_penalty_arithmetic_on_fixed_annotations() -> None:
    errors = [
        MqmError(span="a", category="accuracy", severity="major"),
        MqmError(span="b", category="fluency", severity="minor", subtype="translationese"),
        MqmError(span="c", category="locale", severity="critical"),
    ]
    assert penalty(errors, WEIGHTS) == 31.0  # 5 + 1 + 25
    assert mqm_score(6.0, 20) == 70.0  # 100 - 6 x 100 / 20
    assert mqm_score(31.0, 20) == 0.0  # floored
    assert mqm_score(0.0, 5) == 100.0


def test_words_come_from_the_profile_not_whitespace() -> None:
    assert target_words("The insured must pay.", EN) == 4
    assert target_words("ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัย", TH) > 1  # no spaces in Thai
    assert target_words("保険者は保険金を支払う。", JA) > 1


def test_a_clean_answer_scores_100() -> None:
    critique = _critique(_answer([], []))
    scores = score_mqm(critique, [0, 1], [t for _, t in PAIRS], EN, WEIGHTS)
    assert [unit.score for unit in scores.units] == [100.0, 100.0]
    assert scores.document.score == 100.0
    assert scores.translationese == 0
    assert scores.translationese_units == [0, 0]
    assert scores.usage.cost_usd == 0.003
    assert scores.critic_model == "fake/critic"
    assert scores.template_id is not None
    assert scores.template_id.startswith("critique.v2@")


def test_errors_and_translationese_are_counted_per_segment_and_document() -> None:
    answer = _answer(
        [_error("must pay", "fluency", "minor", "translationese")],
        [_error("does not cover", "accuracy", "major")],
    )
    scores = score_mqm(_critique(answer), [0, 1], [t for _, t in PAIRS], EN, WEIGHTS)
    words = [target_words(t, EN) for _, t in PAIRS]
    assert scores.units[0].score == pytest.approx(100 - 1 * 100 / words[0])
    assert scores.units[1].score == pytest.approx(100 - 5 * 100 / words[1])
    assert scores.document.score == pytest.approx(100 - 6 * 100 / sum(words))
    assert scores.translationese_units == [1, 0]
    assert scores.translationese == 1
    assert [(e.segment_index, e.category, e.subtype) for e in scores.errors] == [
        (0, "fluency", "translationese"),
        (1, "accuracy", None),
    ]
    assert scores.errors[0].span == "must pay"


def test_a_failed_parse_is_none_never_100() -> None:
    scores = score_mqm(_critique("not json"), [0, 1], [t for _, t in PAIRS], EN, WEIGHTS)
    assert scores.document.score is None
    assert scores.document.reason == CRITIQUE_FAILED
    assert all(unit.score is None for unit in scores.units)
    assert scores.translationese is None
    assert CRITIQUE_FAILED_WARNING in scores.warnings
    assert scores.usage.cost_usd == 0.003  # the call still cost money


def test_a_dropped_span_stays_counted() -> None:
    answer = _answer([_error("not in the translation", "accuracy", "major")], [])
    scores = score_mqm(_critique(answer), [0, 1], [t for _, t in PAIRS], EN, WEIGHTS)
    assert scores.dropped == 1
    assert DROPPED_ANNOTATIONS_WARNING.format(count=1) in scores.warnings
    assert scores.document.score == 100.0


def test_a_unit_with_no_translation_is_not_scored() -> None:
    critique = _critic(_answer([])).critique(PAIRS[:1], TH, EN, "th-TH", "en-GB")
    scores = score_mqm(critique, [0], [PAIRS[0][1], ""], EN, WEIGHTS)
    assert scores.units[1].reason == NO_TRANSLATION
    assert scores.translationese_units == [0, None]


def test_v2_reads_locale_and_translationese() -> None:
    answer = _answer(
        [_error("The insured", "locale", "minor")],
        [_error("does not cover", "style", "minor", "translationese")],
    )
    critique = _critique(answer)
    assert critique.dropped == 0
    assert [e.category for errors in critique.errors for e in errors] == ["locale", "style"]


def test_v2_drops_translationese_on_another_category() -> None:
    answer = _answer([_error("must pay", "accuracy", "minor", "translationese")], [])
    assert _critique(answer).dropped == 1


def test_v1_is_unchanged_locale_and_subtypes_are_not_its_own() -> None:
    drafts = [t for _, t in PAIRS]
    answer = _answer(
        [_error("must pay", "locale", "minor")],
        [_error("does not cover", "fluency", "minor", "translationese")],
    )
    errors, parsed, warnings = parse_critique(answer, drafts)
    assert parsed
    assert errors[0] == []  # locale is not a v1 category: dropped and counted
    assert errors[1][0].subtype is None  # v1 reads the answer as before subtypes existed
    assert warnings == [DROPPED_ANNOTATIONS_WARNING.format(count=1)]
    assert MqmCritic(ScriptedChatModel(answer), PACKAGED_PROMPTS).template_id.startswith(
        "critique.v1@"
    )


def test_annotations_without_a_subtype_serialise_as_before() -> None:
    error = MqmError(span="x", category="fluency", severity="minor", explanation="why")
    assert error.model_dump() == {
        "span": "x",
        "category": "fluency",
        "severity": "minor",
        "explanation": "why",
    }
    signals = SegmentSignals(index=0, source="x", critique=[error])
    assert "subtype" not in signals.model_dump_json()
    tagged = error.model_copy(update={"subtype": "translationese"})
    assert tagged.model_dump()["subtype"] == "translationese"


def test_critique_v2_has_no_language_specific_rules() -> None:
    text = (PACKAGED_PROMPTS / "critique.v2.md").read_text(encoding="utf-8")
    rules = text.split("<!-- section: system -->", 1)[1]
    # Only ASCII (the arrow in examples aside): no Thai, Japanese or Vietnamese text.
    assert not re.search(r"[^\x00-\x7f]", rules)
    # Languages come in as $placeholders. The one exception is the output instruction that
    # explanations are written in English, which v1 has too.
    rules = rules.replace('"explanation" is at most 20 words, in English', "")
    names = [get_profile(code).name for code in available_languages()]
    assert not [name for name in names if name in rules]
