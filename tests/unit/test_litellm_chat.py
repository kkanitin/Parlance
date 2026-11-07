import pytest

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
    assert usage.cost_usd is not None and usage.cost_usd > 0
