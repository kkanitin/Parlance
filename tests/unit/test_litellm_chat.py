import litellm
import pytest

from parlance.models import Usage
from parlance.translators.litellm_chat import LiteLLMChatModel


def test_completion_through_litellm_without_network() -> None:
    # LiteLLM's mock_response short-circuits the provider call.
    model = LiteLLMChatModel(
        "openai/gpt-4o-mini", completion_kwargs={"mock_response": "[1] ผู้เอาประกันภัย"}
    )
    completion = model.complete("system", "[1] insured")
    assert completion.text == "[1] ผู้เอาประกันภัย"
    assert completion.usage.input_tokens >= 0
    assert completion.model


def test_cloud_model_uses_the_provider_price() -> None:
    model = LiteLLMChatModel(
        "openai/gpt-4o-mini",
        usd_per_1k_input_tokens=99.0,  # ignored: LiteLLM has a price
        completion_kwargs={"mock_response": "[1] x"},
    )
    usage = model.complete("system", "[1] insured").usage
    assert usage.pricing == "provider"
    assert usage.cost_usd is not None
    assert usage.cost_usd < 1


def test_local_model_with_placeholder_zero_price_is_not_priced() -> None:
    # LiteLLM lists this Ollama model at 0.0; that is not a real price.
    model = LiteLLMChatModel("ollama_chat/qwen3:8b", completion_kwargs={"mock_response": "[1] x"})
    usage = model.complete("system", "[1] insured").usage
    assert (usage.cost_usd, usage.pricing) == (None, "not priced")


def test_unpriced_model_uses_configured_rates() -> None:
    model = LiteLLMChatModel(
        "hosted_vllm/Qwen/Qwen3-8B",
        usd_per_1k_input_tokens=0.5,
        usd_per_1k_output_tokens=2.0,
        completion_kwargs={"mock_response": "[1] x"},
    )
    usage = model.complete("system", "[1] insured").usage
    assert usage.pricing == "configured"
    expected = (usage.input_tokens * 0.5 + usage.output_tokens * 2.0) / 1000
    assert usage.cost_usd == pytest.approx(expected)
    assert usage.cost_usd is not None
    assert usage.cost_usd > 0


# --- cached input tokens (PAR-50) -----------------------------------------------------


class _Details:
    def __init__(self, cached_tokens: int | None) -> None:
        self.cached_tokens = cached_tokens


class _CachedUsage:
    """LiteLLM's usage shape for Anthropic: prompt_tokens includes cache reads and writes."""

    def __init__(self, prompt: int, read: int | None, write: int | None) -> None:
        self.prompt_tokens = prompt
        self.completion_tokens = 20
        self.prompt_tokens_details = _Details(read)
        self.cache_read_input_tokens = read
        self.cache_creation_input_tokens = write


class _Response:
    def __init__(self, usage: object) -> None:
        message = type("Message", (), {"content": "[1] x"})()
        self.choices = [type("Choice", (), {"message": message})()]
        self.usage = usage
        self.model = "anthropic/claude-sonnet-5-5"


def _complete_with(monkeypatch: pytest.MonkeyPatch, usage: object) -> Usage:
    monkeypatch.setattr(litellm, "completion", lambda **_: _Response(usage))
    monkeypatch.setattr(litellm, "completion_cost", lambda **_: 0.001)
    return LiteLLMChatModel("anthropic/claude-sonnet-5-5").complete("system", "[1] x").usage


def test_cache_read_and_write_tokens_are_recorded(monkeypatch: pytest.MonkeyPatch) -> None:
    usage = _complete_with(monkeypatch, _CachedUsage(prompt=1000, read=600, write=300))
    assert usage.input_tokens == 1000
    assert usage.cache_read_input_tokens == 600
    assert usage.cache_creation_input_tokens == 300
    assert usage.uncached_input_tokens == 100


def test_cached_tokens_from_prompt_tokens_details_only(monkeypatch: pytest.MonkeyPatch) -> None:
    # OpenAI-compatible providers report reads only in prompt_tokens_details.
    shape = _CachedUsage(prompt=500, read=200, write=None)
    del shape.cache_read_input_tokens
    usage = _complete_with(monkeypatch, shape)
    assert (usage.cache_read_input_tokens, usage.cache_creation_input_tokens) == (200, 0)


def test_providers_without_caching_report_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    plain = type("PlainUsage", (), {"prompt_tokens": 50, "completion_tokens": 5})()
    usage = _complete_with(monkeypatch, plain)
    assert (usage.cache_read_input_tokens, usage.cache_creation_input_tokens) == (0, 0)
    assert usage.uncached_input_tokens == 50


def test_usage_sums_cache_tokens() -> None:
    total = Usage(input_tokens=10, cache_read_input_tokens=4) + Usage(
        input_tokens=20, cache_read_input_tokens=6, cache_creation_input_tokens=3
    )
    assert (total.input_tokens, total.cache_read_input_tokens) == (30, 10)
    assert total.cache_creation_input_tokens == 3


def test_adding_an_empty_usage_keeps_the_pricing() -> None:
    """`Usage()` stands for "no call", so a total keeps the pricing of the calls it has."""
    priced = Usage(input_tokens=10, output_tokens=5, cost_usd=0.001, pricing="provider")
    assert priced + Usage() == priced
    assert Usage() + priced == priced
    assert Usage() + Usage() == Usage()
    # A real call with no tokens is still a call: it takes part in the pricing as usual.
    other = Usage(pricing="configured")
    assert (priced + other).pricing is None


def _sent_system(monkeypatch: pytest.MonkeyPatch, model: str, prompt_cache: bool) -> object:
    sent: dict[str, object] = {}

    def completion(**kwargs: object) -> _Response:
        sent.update(kwargs)
        return _Response(type("PlainUsage", (), {"prompt_tokens": 5, "completion_tokens": 1})())

    monkeypatch.setattr(litellm, "completion", completion)
    monkeypatch.setattr(litellm, "completion_cost", lambda **_: 0.001)
    LiteLLMChatModel(model, prompt_cache=prompt_cache).complete("system text", "[1] x")
    messages = sent["messages"]
    assert isinstance(messages, list)
    return messages[0]["content"]


def test_prompt_cache_marks_the_system_message_for_anthropic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # PAR-175: the documented content-block form (LiteLLM prompt caching docs).
    assert _sent_system(monkeypatch, "anthropic/claude-sonnet-5-5", prompt_cache=True) == [
        {"type": "text", "text": "system text", "cache_control": {"type": "ephemeral"}}
    ]


def test_prompt_cache_off_or_another_provider_sends_a_plain_string(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _sent_system(monkeypatch, "anthropic/claude-sonnet-5-5", prompt_cache=False) == (
        "system text"
    )
    assert _sent_system(monkeypatch, "ollama_chat/qwen3:8b", prompt_cache=True) == "system text"
    assert _sent_system(monkeypatch, "openai/gpt-5", prompt_cache=True) == "system text"
