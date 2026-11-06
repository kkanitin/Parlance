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
