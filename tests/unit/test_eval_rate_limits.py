"""Rate limits during eval runs (PAR-54): back off and retry, count the retries."""

import threading
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from litellm.exceptions import AuthenticationError, RateLimitError

from parlance.errors import ModelCallError
from parlance.eval.dataset import load_dataset
from parlance.eval.runner import RateLimitBackoff, run_eval
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, Mode
from parlance.pipeline.runner import TranslationPipeline
from parlance.prompt_template import PromptBuilder
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from parlance.translators.base import ChatCompletion, is_rate_limit
from parlance.translators.google_translate import GoogleTranslateError, GoogleTranslator
from tests.fakes import FakeChatModel

ROOT = Path(__file__).resolve().parents[2]
SMOKE = ROOT / "tests" / "fixtures" / "smoke.jsonl"
NO_WAIT = RateLimitBackoff(max_retries=3, base_seconds=0.0)


def _rate_limited(model: str) -> Exception:
    return RateLimitError(message="slow down", llm_provider="anthropic", model=model)


def _bad_key(model: str) -> Exception:
    return AuthenticationError(message="bad key", llm_provider="anthropic", model=model)


class FlakyChatModel:
    """Raises ``error(model)`` for the first ``failures`` calls, then answers like FakeChatModel."""

    name = "fake/flaky"

    def __init__(self, failures: int, error: Callable[[str], Exception] = _rate_limited) -> None:
        self._remaining = failures
        self._error = error
        self._lock = threading.Lock()
        self._answer = FakeChatModel()

    def complete(self, system: str, user: str) -> ChatCompletion:
        with self._lock:
            fail = self._remaining > 0
            self._remaining -= fail
        if fail:
            raise self._error(self.name)
        return self._answer.complete(system, user)


def _pipeline(chat: FlakyChatModel, terms: list[GlossaryTerm]) -> TranslationPipeline:
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository(terms + reverse_terms(terms)),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(ROOT / "src" / "parlance" / "prompts"),
        chat_model=chat,
    )


@pytest.mark.parametrize("concurrency", [1, 4])
def test_rate_limited_calls_are_retried_until_translated(
    glossary_terms: list[GlossaryTerm], concurrency: int
) -> None:
    items = load_dataset(SMOKE)
    pipeline = _pipeline(FlakyChatModel(failures=5), glossary_terms)
    waits: list[float] = []

    results = run_eval(
        items,
        [Mode.PLAIN],
        pipeline.translate,
        glossary_terms,
        concurrency=concurrency,
        backoff=RateLimitBackoff(max_retries=10, base_seconds=0.0),
        sleep=waits.append,
    )

    assert [r.error for r in results] == [None] * len(items)
    assert sum(r.rate_limit_retries for r in results) == 5
    assert len(waits) == 5


def test_other_errors_are_recorded_without_retry(glossary_terms: list[GlossaryTerm]) -> None:
    items = load_dataset(SMOKE)
    pipeline = _pipeline(FlakyChatModel(2, _bad_key), glossary_terms)
    waits: list[float] = []

    results = run_eval(
        items, [Mode.PLAIN], pipeline.translate, glossary_terms, backoff=NO_WAIT, sleep=waits.append
    )

    errors = [r.error for r in results if r.error]
    assert len(errors) == 2
    assert all(e.startswith("ModelCallError: AuthenticationError") for e in errors)
    assert waits == []
    assert all(r.rate_limit_retries == 0 for r in results)


def test_retries_give_up_after_max_and_record_the_error(
    glossary_terms: list[GlossaryTerm],
) -> None:
    [item] = load_dataset(SMOKE)[:1]
    pipeline = _pipeline(FlakyChatModel(failures=100), glossary_terms)
    waits: list[float] = []

    [result] = run_eval(
        [item],
        [Mode.PLAIN],
        pipeline.translate,
        glossary_terms,
        backoff=NO_WAIT,
        sleep=waits.append,
    )

    assert result.error is not None
    assert "RateLimitError" in result.error
    assert result.rate_limit_retries == NO_WAIT.max_retries
    assert len(waits) == NO_WAIT.max_retries


def test_backoff_grows_exponentially_with_full_jitter_up_to_the_cap() -> None:
    backoff = RateLimitBackoff(base_seconds=2.0, max_seconds=10.0)
    for retry, ceiling in [(0, 2.0), (1, 4.0), (2, 8.0), (3, 10.0), (8, 10.0)]:
        delays = [backoff.delay(retry) for _ in range(200)]
        assert all(0.0 <= d <= ceiling for d in delays)
        assert max(delays) > ceiling / 2  # spread over the range, not a fixed wait


def test_rate_limits_are_recognised_through_wrapping() -> None:
    limited = RateLimitError(message="slow down", llm_provider="anthropic", model="m")
    with pytest.raises(ModelCallError) as wrapped:
        raise ModelCallError("RateLimitError: slow down") from limited
    assert is_rate_limit(wrapped.value)
    assert not is_rate_limit(ModelCallError("timeout"))
    assert not is_rate_limit(
        AuthenticationError(message="bad key", llm_provider="anthropic", model="m")
    )


@pytest.mark.parametrize(("status", "limited"), [(429, True), (500, False)])
def test_google_errors_carry_their_status(status: int, limited: bool) -> None:
    client = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(status)))
    translator = GoogleTranslator(api_key="key", client=client)
    with pytest.raises(GoogleTranslateError) as caught:
        translator.translate(["hello"], "en", "th")
    assert caught.value.status_code == status
    assert is_rate_limit(caught.value) is limited
