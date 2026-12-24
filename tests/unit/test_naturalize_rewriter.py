"""Naturalize rewrite (PAR-220): a language-neutral prompt without the source, a cache-stable
system message, and a bad answer that keeps the draft."""

import re
from collections.abc import Sequence
from pathlib import Path

import pytest

from parlance.models import Usage
from parlance.naturalize.rewriter import (
    MAX_PRECEDING_SEGMENTS,
    NATURALIZE_EMPTY_WARNING,
    NATURALIZE_FAILED_WARNING,
    NATURALIZE_NUMBERING_WARNING,
    Rewrite,
    Rewriter,
)
from parlance.profiles import RegisterOption, get_profile
from parlance.profiles.registry import available_languages
from parlance.prompt_template import PromptTemplate
from parlance.translators.base import ChatCompletion, ChatModel
from tests.fakes import FakeChatModel, ScriptedChatModel

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"
TEMPLATE = PROMPTS_DIR / "naturalize.v2.md"
TH = get_profile("th")
DRAFTS = [
    "ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัย",
    "อ่านกรมธรรม์ของท่าน  \n",  # odd whitespace, kept when the answer does not change it
    "เก็บไว้",
]


def _rewrite(
    chat: ChatModel,
    drafts: Sequence[str] = DRAFTS,
    *,
    genre: str | None = None,
    register: RegisterOption | None = None,
    register_domain: str | None = None,
    preceding: Sequence[str] = (),
    pack: str | None = None,
    native_example: str | None = None,
) -> Rewrite:
    return Rewriter(PROMPTS_DIR).rewrite(
        chat,
        drafts,
        TH,
        target_locale="th-TH",
        genre=genre,
        register=register,
        register_domain=register_domain,
        preceding=preceding,
        pack=pack,
        native_example=native_example,
    )


# --- The prompt -------------------------------------------------------------------------


def test_the_prompt_names_no_language_uses_only_latin_script_and_has_no_source() -> None:
    raw = TEMPLATE.read_text(encoding="utf-8")
    names = {get_profile(code).name for code in available_languages()}
    assert names >= {"Thai", "English", "Japanese", "Vietnamese"}
    for name in names:
        assert not re.search(rf"\b{name}\b", raw, re.IGNORECASE), name
    # Letters only from the Latin alphabet: no other script carries a language's examples.
    assert all(ord(ch) < 0x250 for ch in raw if ch.isalpha()), "a non-Latin letter"
    template = PromptTemplate(TEMPLATE)
    assert set(template.sections) == {
        "system",
        "user",
        "genre",
        "register",
        "pack",
        "examples",
        "context",
    }
    assert "$source" not in raw  # no $source, $source_name or $source_locale
    assert not any("source" in name for name in template.sections)
    for placeholder in ("$target_name", "$target_locale"):
        assert placeholder in template.sections["system"]


def test_the_system_message_names_the_target_and_the_user_message_numbers_the_drafts() -> None:
    chat = FakeChatModel(reply=lambda text: text)
    result = _rewrite(chat, ["บรรทัดหนึ่ง\nบรรทัดสอง", "เก็บไว้"])
    [(system, user)] = chat.prompts
    flat = " ".join(system.split())
    assert flat.startswith("You are an editor who writes natively in Thai (th-TH).")
    assert '"[n] rewritten text"' in flat
    assert user.endswith("texts:\n\n[1] บรรทัดหนึ่ง บรรทัดสอง\n[2] เก็บไว้")  # one line each
    assert "Earlier text" not in user
    # The echo is the flattened draft: whitespace only, so not a rewrite.
    assert result.rewritten == [False, False]
    assert result.texts == ["บรรทัดหนึ่ง\nบรรทัดสอง", "เก็บไว้"]


def test_the_system_message_is_the_same_for_every_call_of_one_document() -> None:
    register = TH.register_options()[0]
    chat = FakeChatModel(reply=lambda text: text)
    for drafts, preceding in ((DRAFTS, ()), (["อื่น"], ["ก่อนหน้า"])):
        _rewrite(
            chat,
            drafts,
            genre="insurance policy",
            register=register,
            register_domain="insurance",
            preceding=preceding,
            pack="- a pattern",
        )
    [(first_system, first_user), (second_system, second_user)] = chat.prompts
    assert first_system == second_system
    assert first_user != second_user
    for draft in (*DRAFTS, "อื่น", "ก่อนหน้า"):
        assert draft.strip() not in first_system


def test_genre_register_pack_and_example_appear_only_when_given() -> None:
    register = TH.register_options()[0]
    chat = FakeChatModel(reply=lambda text: text)
    _rewrite(chat)
    _rewrite(chat, genre="  ", pack="\n", native_example=" ")  # blank is not given
    _rewrite(
        chat,
        genre="insurance policy",
        register=register,
        register_domain="insurance",
        pack="- pattern one\n- pattern two",
        native_example="ข้อความที่เขียนเป็นภาษาไทย",
    )
    bare, blank, full = (system for system, _ in chat.prompts)
    assert bare == blank
    for label in ("Genre:", "Register:", "Signs of translation", "Text written natively"):
        assert label not in bare
    assert full.startswith(bare + "\n\n")
    assert full.endswith(
        "\n\nGenre: insurance policy"
        f"\n\nRegister: {register.instruction_for('insurance')}"
        "\n\nSigns of translation that are common in Thai, each with the native alternative:"
        "\n- pattern one\n- pattern two"
        "\n\nText written natively in Thai in this genre, to show its tone and phrasing. Do not"
        " copy\nits wording, facts or terms into the texts:\n<<<\nข้อความที่เขียนเป็นภาษาไทย\n>>>"
    )
    assert all("Genre:" not in user and "<<<" not in user for _, user in chat.prompts)


def test_version_one_without_an_examples_section_still_renders_a_pack() -> None:
    chat = FakeChatModel(reply=lambda text: text)
    Rewriter(PROMPTS_DIR, version="v1").rewrite(
        chat, ["เก็บไว้"], TH, target_locale="th-TH", pack="- pattern"
    )
    [(system, _)] = chat.prompts
    assert system.endswith("Language-specific patterns to avoid:\n- pattern")


def test_the_genre_template_is_version_two_with_a_swappable_list_and_more_excerpts() -> None:
    raw = (PROMPTS_DIR / "naturalize.v3.md").read_text(encoding="utf-8")
    for code in available_languages():
        assert not re.search(rf"\b{get_profile(code).name}\b", raw, re.IGNORECASE)
    assert all(ord(ch) < 0x250 for ch in raw if ch.isalpha()), "a non-Latin letter"
    assert "$source" not in raw
    old, new = PromptTemplate(TEMPLATE), PromptTemplate(PROMPTS_DIR / "naturalize.v3.md")
    names = {"target_name": "X", "target_locale": "x"}
    # With no set phrases v3 is v2 plus the excerpts, so only the excerpts can differ.
    general = new.render("signs", **names)
    assert new.render("system", signs=general, **names) == old.render("system", **names)
    for section in ("user", "genre", "register", "pack", "context"):
        assert new.sections[section] == old.sections[section]


def test_the_preceding_context_is_the_last_segments_flattened() -> None:
    assert MAX_PRECEDING_SEGMENTS == 3
    chat = FakeChatModel(reply=lambda text: text)
    _rewrite(chat, ["เก็บไว้"], preceding=["หนึ่ง", "สอง", "สาม\nต่อ", "  ", "สี่"])
    [(system, user)] = chat.prompts
    assert user == (
        "Earlier text of the same document, for context only; do not rewrite it:\n"
        "<<<\nสอง\nสาม ต่อ\nสี่\n>>>\n\n"
        "Rewrite each of these Thai (th-TH) texts:\n\n[1] เก็บไว้"
    )
    assert "หนึ่ง" not in user
    assert "สอง" not in system


# --- The answer -------------------------------------------------------------------------


def test_answers_are_mapped_back_by_number() -> None:
    answer = "[3] เก็บรักษาไว้\n[1] ผู้เอาประกันภัยต้องจ่ายเบี้ย\n[2] อ่านกรมธรรม์ของคุณ"
    chat = ScriptedChatModel(answer)
    result = _rewrite(chat)
    assert result.texts == ["ผู้เอาประกันภัยต้องจ่ายเบี้ย", "อ่านกรมธรรม์ของคุณ", "เก็บรักษาไว้"]
    assert result.rewritten == [True, True, True]
    assert result.warnings == []
    assert result.model == "fake/scripted"
    assert result.usage == Usage(input_tokens=30, output_tokens=12, cost_usd=0.003)
    assert result.raw == answer
    assert result.template_id.startswith("naturalize.v2@")


def test_an_unchanged_answer_keeps_the_draft_byte_for_byte() -> None:
    answer = "[1] ผู้เอาประกันภัยต้องจ่ายเบี้ย\n[2] อ่านกรมธรรม์ของท่าน\n[3] เก็บไว้"
    result = _rewrite(ScriptedChatModel(answer))
    assert result.rewritten == [True, False, False]
    assert result.texts[1] is DRAFTS[1]  # whitespace and all
    assert result.texts[2] is DRAFTS[2]
    assert result.warnings == []


@pytest.mark.parametrize(
    ("answer", "count"),
    [
        ("[1]\n[2] อ่านกรมธรรม์ของคุณ\n[3]   ", 2),
        ("[1] ...\n[2] อ่านกรมธรรม์ของคุณ\n[3] -", 2),
        ("[1] \u200b\n[2] อ่านกรมธรรม์ของคุณ\n[3] เก็บไว้", 1),
        # Text moved into segment 1: keeping 2's draft would say it twice.
        ("[1] ผู้เอาประกันภัยต้องจ่ายเบี้ยและอ่านกรมธรรม์\n[2] (merged with 1)\n[3] เก็บไว้", 1),
        ("[1] ผู้เอาประกันภัยต้องจ่ายเบี้ยและอ่านกรมธรรม์\n[2] (merged)\n[3] เก็บไว้", 1),
    ],
    ids=["blank", "punctuation", "zero-width", "merged-with", "merged"],
)
def test_an_empty_or_merged_answer_keeps_every_draft_and_warns(answer: str, count: int) -> None:
    result = _rewrite(ScriptedChatModel(answer))
    assert result.texts == DRAFTS
    assert result.rewritten == [False, False, False]
    assert result.warnings == [NATURALIZE_EMPTY_WARNING.format(count=count)]


@pytest.mark.parametrize(
    "marker", ["(unchanged)", "Unchanged.", "No change needed.", "[no changes]", "*same*"]
)
def test_an_answer_that_says_unchanged_keeps_that_draft(marker: str) -> None:
    result = _rewrite(ScriptedChatModel(f"[1] {marker}\n[2] อ่านกรมธรรม์ของคุณ\n[3] {marker}"))
    assert result.texts == [DRAFTS[0], "อ่านกรมธรรม์ของคุณ", DRAFTS[2]]
    assert result.rewritten == [False, True, False]
    assert result.warnings == []


def test_a_punctuation_only_draft_echoed_back_does_not_stop_the_others() -> None:
    drafts = ["อ่านกรมธรรม์ของท่าน", "♪", "ชำระเบี้ยประกันภัย"]
    answer = "[1] โปรดอ่านกรมธรรม์ของท่าน\n[2] ♪\n[3] ชำระเบี้ยประกันภัย"
    result = _rewrite(ScriptedChatModel(answer), drafts)
    assert result.texts == ["โปรดอ่านกรมธรรม์ของท่าน", "♪", "ชำระเบี้ยประกันภัย"]
    assert result.rewritten == [True, False, False]
    assert result.warnings == []


def test_a_list_wrapped_in_a_code_block_is_parsed() -> None:
    answer = "```text\n[1] ผู้เอาประกันภัยต้องจ่ายเบี้ย\n[2] อ่านกรมธรรม์ของท่าน\n[3] เก็บไว้\n```"
    result = _rewrite(ScriptedChatModel(answer))
    assert result.rewritten == [True, False, False]
    assert result.warnings == []


def test_a_remark_after_the_list_is_broken_numbering_not_part_of_the_last_text() -> None:
    answer = (
        "[1] ผู้เอาประกันภัยต้องจ่ายเบี้ย\n[2] อ่านกรมธรรม์ของคุณ\n[3] เก็บไว้ให้ดี\n\n"
        "Note: only the first text needed a change."
    )
    result = _rewrite(ScriptedChatModel(answer))
    assert result.texts == DRAFTS
    assert result.rewritten == [False, False, False]
    assert result.warnings == [NATURALIZE_NUMBERING_WARNING]


@pytest.mark.parametrize(
    "answer",
    [
        "ผู้เอาประกันภัยต้องจ่ายเบี้ย อ่านกรมธรรม์ของคุณ เก็บรักษาไว้",  # numbering dropped
        "[1] a\n[2] b",  # segment 3 missing
        "[1] a\n[2] b\n[3] c\n[4] d",  # one too many
    ],
)
def test_broken_numbering_keeps_every_draft(answer: str) -> None:
    result = _rewrite(ScriptedChatModel(answer))
    assert result.texts == DRAFTS
    assert result.rewritten == [False, False, False]
    assert result.warnings == [NATURALIZE_NUMBERING_WARNING]
    assert result.usage.cost_usd == 0.003  # the call was made and is paid for
    assert result.raw == answer


def test_a_failed_call_keeps_every_draft_and_names_only_the_error_type() -> None:
    class Failing(ScriptedChatModel):
        def complete(self, system: str, user: str) -> ChatCompletion:
            raise TimeoutError("provider said something with customer text")

    result = _rewrite(Failing("unused"))
    assert result.texts == DRAFTS
    assert result.rewritten == [False, False, False]
    assert result.warnings == [NATURALIZE_FAILED_WARNING.format(error="TimeoutError")]
    assert "customer" not in result.warnings[0]
    assert result.model is None
    assert result.usage == Usage()
    assert result.raw is None


class RateLimitError(Exception):
    status_code = 429


def test_a_rate_limit_is_raised_not_kept_as_the_draft() -> None:
    class Limited(ScriptedChatModel):
        def complete(self, system: str, user: str) -> ChatCompletion:
            raise RateLimitError("slow down")

    with pytest.raises(RateLimitError):
        _rewrite(Limited("unused"))


@pytest.mark.parametrize("drafts", [[], ["", "  \n"]])
def test_no_drafts_to_rewrite_means_no_call(drafts: list[str]) -> None:
    chat = ScriptedChatModel("unused")
    result = _rewrite(chat, drafts)
    assert chat.prompts == []
    assert result.texts == drafts
    assert result.rewritten == [False] * len(drafts)
    assert result.model is None
    assert result.usage == Usage()
    assert result.raw is None
    assert result.warnings == []


def test_blank_drafts_are_not_sent_and_the_rest_are_numbered_without_gaps() -> None:
    chat = ScriptedChatModel("[1] หนึ่งใหม่\n[2] สองใหม่")
    result = _rewrite(chat, ["หนึ่ง", "  ", "สอง"])
    [(_, user)] = chat.prompts
    assert user.endswith("[1] หนึ่ง\n[2] สอง")
    assert result.texts == ["หนึ่งใหม่", "  ", "สองใหม่"]
    assert result.rewritten == [True, False, True]
