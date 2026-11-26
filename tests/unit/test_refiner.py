"""Refine step (PAR-165): only flagged segments change, and a bad answer keeps the draft."""

from pathlib import Path

import pytest

from parlance.models import GlossaryTerm, Usage
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.profiles import get_profile
from parlance.refine.critic import MqmError
from parlance.refine.refiner import (
    REFINE_EMPTY_WARNING,
    REFINE_FAILED_WARNING,
    REFINE_NUMBERING_WARNING,
    Refiner,
    flagged,
)
from parlance.translators.base import ChatCompletion
from tests.fakes import ScriptedChatModel

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"
EN, TH = get_profile("en"), get_profile("th")
PAIRS = [
    ("The insured must pay the premium.", "ผู้รับประกันภัยต้องชำระเบี้ยประกันภัย"),
    ("Read your policy.", "อ่านกรมธรรม์ของท่าน  \n"),  # odd whitespace kept when clean
    ("Keep it.", "เก็บไว้"),
]
TERM = GlossaryTerm(
    term_id="t1",
    source_lang="en",
    target_lang="th",
    domain="insurance",
    source_term="insured",
    target_term="ผู้เอาประกันภัย",
    forbidden_variants=["ผู้รับประกันภัย"],
)
WRONG_TERM = MqmError(
    span="ผู้รับประกันภัย",
    category="terminology",
    severity="major",
    explanation="should be the insured",
)
STYLE = MqmError(span="เก็บ", category="style", severity="minor")


def test_only_flagged_segments_are_sent_and_replaced() -> None:
    answer = "[1] ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัย\n[2] เก็บรักษาไว้"
    chat = ScriptedChatModel(answer)
    result = Refiner(PROMPTS_DIR).refine(
        chat,
        PAIRS,
        [[WRONG_TERM], [], [STYLE]],
        EN,
        TH,
        source_locale="en-US",
        target_locale="th-TH",
    )
    assert result.translations == [
        "ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัย",
        PAIRS[1][1],  # clean: byte-identical, whitespace and all
        "เก็บรักษาไว้",
    ]
    assert result.translations[1] is PAIRS[1][1]
    assert result.refined == [True, False, True]
    assert result.warnings == []
    assert result.model == "fake/scripted"
    assert result.usage == Usage(input_tokens=30, output_tokens=12, cost_usd=0.003)
    assert result.raw == answer  # the answer as written, for the markdown check
    assert result.template_id.startswith("refine.v1@")
    [(system, user)] = chat.prompts
    assert "do not rephrase, reorder or polish" in system
    assert "[1] SOURCE: The insured must pay the premium." in user
    assert "    DRAFT: ผู้รับประกันภัยต้องชำระเบี้ยประกันภัย" in user
    assert '    - "ผู้รับประกันภัย" (terminology, major): should be the insured' in user
    assert '[2] SOURCE: Keep it.\n    DRAFT: เก็บไว้\n    ERRORS:\n    - "เก็บ" (style, minor)\n' in (
        user + "\n"
    )
    assert "Read your policy" not in user  # the clean segment is not sent


def test_no_flagged_segment_means_no_call() -> None:
    chat = ScriptedChatModel("unused")
    result = Refiner(PROMPTS_DIR).refine(
        chat, PAIRS, [[], [], []], EN, TH, source_locale="en-US", target_locale="th-TH"
    )
    assert chat.prompts == []
    assert result.translations == [draft for _, draft in PAIRS]
    assert result.refined == [False, False, False]
    assert result.model is None
    assert result.usage == Usage()
    assert result.raw is None


def test_minor_annotations_can_be_skipped() -> None:
    chat = ScriptedChatModel("[1] ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัย")
    result = Refiner(PROMPTS_DIR).refine(
        chat,
        PAIRS,
        [[WRONG_TERM, STYLE], [], [STYLE]],
        EN,
        TH,
        source_locale="en-US",
        target_locale="th-TH",
        min_severity="major",
    )
    assert result.refined == [True, False, False]
    assert result.translations[2] == "เก็บไว้"
    [(_, user)] = chat.prompts
    assert "(style, minor)" not in user
    assert "Keep it." not in user


def test_only_minor_annotations_with_major_floor_means_no_call() -> None:
    chat = ScriptedChatModel("unused")
    result = Refiner(PROMPTS_DIR).refine(
        chat,
        PAIRS,
        [[], [], [STYLE]],
        EN,
        TH,
        source_locale="en-US",
        target_locale="th-TH",
        min_severity="major",
    )
    assert chat.prompts == []
    assert not any(result.refined)


def test_flagged_keeps_annotations_at_or_above_the_floor() -> None:
    critical = MqmError(span="x", category="accuracy", severity="critical")
    assert flagged([STYLE, WRONG_TERM, critical], "minor") == [STYLE, WRONG_TERM, critical]
    assert flagged([STYLE, WRONG_TERM, critical], "major") == [WRONG_TERM, critical]
    assert flagged([STYLE, WRONG_TERM, critical], "critical") == [critical]


@pytest.mark.parametrize(
    "answer",
    [
        "ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัย เก็บรักษาไว้",  # numbering dropped
        "[1] ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัย",  # segment 2 missing
        "[1] a\n[2] b\n[3] c",  # one too many
    ],
)
def test_broken_numbering_keeps_every_draft(answer: str) -> None:
    result = Refiner(PROMPTS_DIR).refine(
        ScriptedChatModel(answer),
        PAIRS,
        [[WRONG_TERM], [], [STYLE]],
        EN,
        TH,
        source_locale="en-US",
        target_locale="th-TH",
    )
    assert result.translations == [draft for _, draft in PAIRS]
    assert result.refined == [False, False, False]
    assert result.warnings == [REFINE_NUMBERING_WARNING]
    assert result.usage.cost_usd == 0.003  # the call was made and is paid for


def test_a_failed_call_keeps_every_draft() -> None:
    class Failing(ScriptedChatModel):
        def complete(self, system: str, user: str) -> ChatCompletion:
            raise TimeoutError("provider said something with customer text")

    result = Refiner(PROMPTS_DIR).refine(
        Failing("unused"),
        PAIRS,
        [[WRONG_TERM], [], []],
        EN,
        TH,
        source_locale="en-US",
        target_locale="th-TH",
    )
    assert result.translations == [draft for _, draft in PAIRS]
    assert result.warnings == [REFINE_FAILED_WARNING.format(error="TimeoutError")]
    assert "customer" not in result.warnings[0]
    assert result.usage == Usage()


def test_an_empty_answer_keeps_that_segment_draft() -> None:
    result = Refiner(PROMPTS_DIR).refine(
        ScriptedChatModel("[1]\n[2] เก็บรักษาไว้"),
        PAIRS,
        [[WRONG_TERM], [], [STYLE]],
        EN,
        TH,
        source_locale="en-US",
        target_locale="th-TH",
    )
    assert result.translations[0] == PAIRS[0][1]
    assert result.translations[2] == "เก็บรักษาไว้"
    assert result.refined == [False, False, True]
    assert result.warnings == [REFINE_EMPTY_WARNING.format(count=1)]


def test_glossary_and_register_are_worded_as_in_the_draft_prompt() -> None:
    register = TH.register_options()[0]
    chat = ScriptedChatModel("[1] ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัย")
    Refiner(PROMPTS_DIR).refine(
        chat,
        PAIRS,
        [[WRONG_TERM], [], []],
        EN,
        TH,
        source_locale="en-US",
        target_locale="th-TH",
        glossary=[TERM],
        register=register,
        register_domain="insurance",
    )
    [(_, user)] = chat.prompts
    draft_prompt = PromptBuilder(PROMPTS_DIR).build(
        [],
        EN,
        TH,
        source_locale="en-US",
        target_locale="th-TH",
        glossary=[TERM],
        register=register,
        register_domain="insurance",
    )
    glossary_and_register = draft_prompt.user.split("\n\nTranslate these segments")[0]
    assert "- insured → ผู้เอาประกันภัย (forbidden: ผู้รับประกันภัย)" in glossary_and_register
    assert register.instruction_for("insurance") in glossary_and_register
    assert user.startswith(glossary_and_register + "\n\nFix these draft translations")


def test_errors_must_line_up_with_pairs() -> None:
    with pytest.raises(ValueError, match="3 pairs but 2 error lists"):
        Refiner(PROMPTS_DIR).refine(
            ScriptedChatModel("unused"),
            PAIRS,
            [[], []],
            EN,
            TH,
            source_locale="en-US",
            target_locale="th-TH",
        )


class RateLimitError(Exception):
    status_code = 429


def test_a_rate_limit_is_raised_not_kept_as_the_draft() -> None:
    class Limited(ScriptedChatModel):
        def complete(self, system: str, user: str) -> ChatCompletion:
            raise RateLimitError("slow down")

    with pytest.raises(RateLimitError):
        Refiner(PROMPTS_DIR).refine(
            Limited("unused"),
            PAIRS,
            [[WRONG_TERM], [], []],
            EN,
            TH,
            source_locale="en-US",
            target_locale="th-TH",
        )
