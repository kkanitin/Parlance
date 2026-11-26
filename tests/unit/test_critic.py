"""MQM critic (PAR-164): structured annotations, and no guessing when the answer is bad."""

import json
from pathlib import Path
from typing import Any

import pytest

from parlance.config import Settings
from parlance.fact_check.check import check_facts
from parlance.models import GlossaryTerm, Usage
from parlance.pipeline.factory import build_critic
from parlance.profiles import get_profile
from parlance.refine.critic import (
    CRITIQUE_FAILED_WARNING,
    DROPPED_ANNOTATIONS_WARNING,
    MqmCritic,
    MqmError,
    format_context,
    parse_critique,
)
from parlance.translators.litellm_chat import LiteLLMChatModel
from tests.fakes import FakeCriticChatModel

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"
EN, TH = get_profile("en"), get_profile("th")
PAIRS = [
    ("The insured must pay the premium.", "ผู้รับประกันภัยต้องชำระเบี้ยประกันภัย"),
    ("Read your policy.", "อ่านกรมธรรม์ของท่าน"),
]
DRAFTS = [draft for _, draft in PAIRS]
TERM = GlossaryTerm(
    term_id="t1",
    source_lang="en",
    target_lang="th",
    domain="insurance",
    source_term="insured",
    target_term="ผู้เอาประกันภัย",
)


def _answer(*segments: tuple[int, list[Any]]) -> str:
    return json.dumps(
        {"segments": [{"n": n, "errors": errors} for n, errors in segments]}, ensure_ascii=False
    )


def _error(span: str, category: str = "terminology", severity: str = "major") -> dict[str, Any]:
    return {"span": span, "category": category, "severity": severity, "explanation": "why"}


def test_valid_annotations_are_read_per_segment() -> None:
    answer = _answer((1, [_error("ผู้รับประกันภัย")]), (2, []))
    errors, parsed, warnings = parse_critique(answer, DRAFTS)
    assert parsed
    assert warnings == []
    assert errors == [
        [
            MqmError(
                span="ผู้รับประกันภัย",
                category="terminology",
                severity="major",
                explanation="why",
            )
        ],
        [],
    ]


def test_a_fenced_answer_is_read() -> None:
    answer = "```json\n" + _answer((1, [_error("ชำระ", "fluency", "minor")]), (2, [])) + "\n```"
    errors, parsed, _ = parse_critique(answer, DRAFTS)
    assert parsed
    assert [e.span for e in errors[0]] == ["ชำระ"]


def test_segment_order_in_the_answer_does_not_matter() -> None:
    answer = _answer((2, [_error("กรมธรรม์")]), (1, []))
    errors, parsed, _ = parse_critique(answer, DRAFTS)
    assert parsed
    assert errors[0] == []
    assert [e.span for e in errors[1]] == ["กรมธรรม์"]


@pytest.mark.parametrize(
    "answer",
    [
        "not json at all",
        '{"segments": [{"n": 1, "errors": []}',  # truncated
        "[]",  # not an object
        '{"errors": []}',  # no segments
        _answer((1, [])),  # segment 2 missing
        _answer((1, []), (1, []), (2, [])),  # duplicate number
        _answer((1, []), (2, []), (3, [])),  # out of range
        _answer((0, []), (1, [])),  # out of range
        '{"segments": [{"n": "1", "errors": []}, {"n": 2, "errors": []}]}',  # number as text
        '{"segments": [{"n": true, "errors": []}, {"n": 2, "errors": []}]}',
        '{"segments": [{"n": 1, "errors": "none"}, {"n": 2, "errors": []}]}',
        '{"segments": ["1", {"n": 2, "errors": []}]}',
    ],
)
def test_an_unusable_answer_gives_no_annotations_and_a_warning(answer: str) -> None:
    errors, parsed, warnings = parse_critique(answer, DRAFTS)
    assert not parsed
    assert errors == [[], []]
    assert warnings == [CRITIQUE_FAILED_WARNING]


def test_a_span_not_in_the_draft_is_dropped_and_the_rest_kept() -> None:
    answer = _answer(
        (
            1,
            [
                _error("ผู้รับประกันภัย"),
                _error("ผู้เอาประกันภัย"),  # the correct term, not in the draft: hallucinated
                _error("insured"),  # quoted from the source
                _error("   "),  # empty
                _error("ชำระ", category="grammar"),  # not an MQM category here
                _error("ชำระ", severity="high"),
                {"span": 5, "category": "accuracy", "severity": "minor"},
                "not an object",
            ],
        ),
        (2, []),
    )
    errors, parsed, warnings = parse_critique(answer, DRAFTS)
    assert parsed
    assert [e.span for e in errors[0]] == ["ผู้รับประกันภัย"]
    assert warnings == [DROPPED_ANNOTATIONS_WARNING.format(count=7)]


def test_a_span_must_be_in_its_own_segment() -> None:
    answer = _answer((1, [_error("กรมธรรม์")]), (2, []))  # segment 2's text
    errors, parsed, warnings = parse_critique(answer, DRAFTS)
    assert parsed
    assert errors == [[], []]
    assert warnings == [DROPPED_ANNOTATIONS_WARNING.format(count=1)]


def test_spans_are_checked_against_the_flattened_draft() -> None:
    drafts = ["first line\n  second   line"]
    answer = _answer((1, [_error(" line second ", "fluency", "minor")]))
    errors, parsed, _ = parse_critique(answer, drafts)
    assert parsed
    assert [e.span for e in errors[0]] == ["line second"]  # outer whitespace trimmed


def test_explanation_is_optional_and_extra_fields_are_ignored() -> None:
    item = {"span": "ชำระ", "category": "style", "severity": "minor", "confidence": 0.4}
    errors, _, warnings = parse_critique(_answer((1, [item]), (2, [])), DRAFTS)
    assert warnings == []
    assert errors[0][0].explanation == ""


def test_critique_returns_annotations_usage_and_model() -> None:
    chat = FakeCriticChatModel(_answer((1, [_error("ผู้รับประกันภัย")]), (2, [])))
    critic = MqmCritic(chat, PROMPTS_DIR)
    critique = critic.critique(PAIRS, EN, TH, "en-US", "th-TH")
    assert critique.parsed
    assert [len(e) for e in critique.errors] == [1, 0]
    assert critique.model == "fake/critic"
    assert critique.usage == Usage(input_tokens=30, output_tokens=12, cost_usd=0.003)
    assert critique.template_id == critic.template_id
    assert critique.template_id.startswith("critique.v1@")
    assert critic.name == "mqm-critic:fake/critic"
    [(system, user)] = chat.prompts
    assert "accuracy" in system
    assert "critical" in system
    assert "[1] SOURCE: The insured must pay the premium." in user
    assert "TRANSLATION: อ่านกรมธรรม์ของท่าน" in user
    assert "glossary" not in user.lower()  # no context given, no context block


def test_a_bad_answer_still_reports_its_usage() -> None:
    critique = MqmCritic(FakeCriticChatModel("sorry, I cannot"), PROMPTS_DIR).critique(
        PAIRS, EN, TH, "en-US", "th-TH"
    )
    assert not critique.parsed
    assert critique.errors == [[], []]
    assert critique.warnings == [CRITIQUE_FAILED_WARNING]
    assert critique.usage.cost_usd == 0.003


def test_no_pairs_means_no_call() -> None:
    chat = FakeCriticChatModel("unused")
    critique = MqmCritic(chat, PROMPTS_DIR).critique([], EN, TH, "en-US", "th-TH")
    assert chat.prompts == []
    assert critique.errors == []
    assert critique.usage == Usage()


def test_glossary_terms_and_fact_issues_are_context_in_the_prompt() -> None:
    report = check_facts("Pay 200,000 baht.", "ชำระเงิน 20,000 บาท", EN, TH)
    assert report.issues
    chat = FakeCriticChatModel(_answer((1, []), (2, [])))
    critique = MqmCritic(chat, PROMPTS_DIR).critique(
        PAIRS, EN, TH, "en-US", "th-TH", terms=[TERM, TERM], fact_issues=report.issues
    )
    [(_, user)] = chat.prompts
    assert user.count("- insured → ผู้เอาประกันภัย") == 1  # listed once
    for issue in report.issues:
        assert f"- {issue.message}" in user
    assert user.index("glossary") < user.index("[1] SOURCE")
    assert critique.errors == [[], []]  # context is never an annotation of its own


def test_format_context_is_empty_without_context() -> None:
    assert format_context([], []) == ""


def test_build_critic_uses_the_critic_model_not_the_translator() -> None:
    settings = Settings(_env_file=None)
    assert settings.critic_model != settings.llm_model
    critic = build_critic(settings)
    assert critic.name == f"mqm-critic:{settings.critic_model}"

    local = Settings(
        _env_file=None,
        critic_model="hosted_vllm/critic",
        llm_api_bases={"hosted_vllm/critic": "http://localhost:8001/v1"},
    )
    chat = build_critic(local)._chat
    assert isinstance(chat, LiteLLMChatModel)
    assert chat._api_base == "http://localhost:8001/v1"
