"""Document summary (PAR-171): one call per document, cached, never fatal."""

import threading
import time

import pytest

from parlance.config import PACKAGED_PROMPTS
from parlance.document_context.summary import (
    SUMMARY_EMPTY_WARNING,
    SUMMARY_MAX_CHARS,
    SUMMARY_SOURCE_CHARS,
    DocumentSummarizer,
)
from parlance.models import Usage
from parlance.profiles import get_profile
from parlance.translators.base import ChatCompletion
from tests.fakes import ScriptedChatModel

EN = get_profile("en")
TH = get_profile("th")
DOCUMENT = (
    'Section 1 This Act is called the Life Insurance Act. "Company" means a licensed insurer.'
)
BRIEF = "Purpose: an act.\nParties: insurers.\nRegister: formal legal."


class _FailingChat:
    name = "fake/failing"

    def __init__(self, error: Exception) -> None:
        self._error = error
        self.calls = 0

    def complete(self, system: str, user: str) -> ChatCompletion:
        self.calls += 1
        raise self._error


class _RateLimitError(Exception):
    status_code = 429


def test_a_summary_is_made_from_the_source_with_its_usage() -> None:
    chat = ScriptedChatModel(BRIEF)
    summary = DocumentSummarizer(PACKAGED_PROMPTS).summarize(chat, DOCUMENT, EN, TH)
    assert summary.text == BRIEF
    assert summary.usage.input_tokens > 0
    assert not summary.cached
    assert not summary.truncated
    assert not summary.warnings
    assert summary.template_id.startswith("summarize_document.v1@")
    [(system, user)] = chat.prompts
    assert "English document into Thai" in system
    assert DOCUMENT in user


def test_the_same_document_is_summarised_once_and_a_hit_costs_nothing() -> None:
    chat = ScriptedChatModel(BRIEF)
    summarizer = DocumentSummarizer(PACKAGED_PROMPTS)
    first = summarizer.summarize(chat, DOCUMENT, EN, TH)
    second = summarizer.summarize(chat, DOCUMENT, EN, TH)
    assert len(chat.prompts) == 1
    assert second.text == first.text
    assert second.cached
    assert second.usage == Usage()


def test_another_direction_or_document_is_a_new_call() -> None:
    chat = ScriptedChatModel(BRIEF)
    summarizer = DocumentSummarizer(PACKAGED_PROMPTS)
    summarizer.summarize(chat, DOCUMENT, EN, TH)
    summarizer.summarize(chat, DOCUMENT, EN, get_profile("ja"))
    summarizer.summarize(chat, DOCUMENT + " More.", EN, TH)
    assert len(chat.prompts) == 3


def test_a_failed_call_gives_no_summary_and_a_warning_and_is_not_cached() -> None:
    chat = _FailingChat(ValueError("boom"))
    summarizer = DocumentSummarizer(PACKAGED_PROMPTS)
    summary = summarizer.summarize(chat, DOCUMENT, EN, TH)
    assert summary.text is None
    assert summary.warnings == ["document summary failed (ValueError); translated without one"]
    summarizer.summarize(chat, DOCUMENT, EN, TH)
    assert chat.calls == 2


def test_a_rate_limit_is_raised_for_the_caller_to_retry() -> None:
    with pytest.raises(_RateLimitError):
        DocumentSummarizer(PACKAGED_PROMPTS).summarize(
            _FailingChat(_RateLimitError()), DOCUMENT, EN, TH
        )


def test_an_empty_answer_gives_no_summary_and_a_warning() -> None:
    summary = DocumentSummarizer(PACKAGED_PROMPTS).summarize(
        ScriptedChatModel("  \n"), DOCUMENT, EN, TH
    )
    assert summary.text is None
    assert summary.warnings == [SUMMARY_EMPTY_WARNING]


def test_a_long_document_is_truncated_at_a_word_and_says_so() -> None:
    chat = ScriptedChatModel(BRIEF)
    long_text = "word " * (SUMMARY_SOURCE_CHARS // 2)
    summary = DocumentSummarizer(PACKAGED_PROMPTS).summarize(chat, long_text, EN, TH)
    assert summary.truncated
    [(_, user)] = chat.prompts
    assert "beginning of a longer document" in user
    sent = user.split("<<<\n", 1)[1].rsplit("\n>>>", 1)[0]
    assert len(sent) <= SUMMARY_SOURCE_CHARS
    assert sent.endswith("word")


def test_a_long_answer_is_capped() -> None:
    summary = DocumentSummarizer(PACKAGED_PROMPTS).summarize(
        ScriptedChatModel("long " * SUMMARY_MAX_CHARS), DOCUMENT, EN, TH
    )
    assert summary.text is not None
    assert len(summary.text) <= SUMMARY_MAX_CHARS


def test_concurrent_callers_share_one_call() -> None:
    def slow(user: str) -> str:
        time.sleep(0.05)
        return BRIEF

    chat = ScriptedChatModel(slow)
    summarizer = DocumentSummarizer(PACKAGED_PROMPTS)
    results = []

    def work() -> None:
        results.append(summarizer.summarize(chat, DOCUMENT, EN, TH))

    threads = [threading.Thread(target=work) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(chat.prompts) == 1
    assert sum(not r.cached for r in results) == 1
    assert {r.text for r in results} == {BRIEF}
