"""LiteLLM-backed chat model: the only LLM client in Parlance.

Any LiteLLM model string works ("anthropic/...", "openai/...", or
"hosted_vllm/..." with ``api_base`` for a local OpenAI-compatible server).
"""

import logging
import os
from typing import Any

# Use the price table bundled with the locked LiteLLM version instead of fetching
# it from GitHub at import: no network at import time, and eval costs are
# reproducible for a given uv.lock. Set to "False" to opt back in.
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

import litellm

from parlance.models import Pricing, Usage
from parlance.translators.base import ChatCompletion
from parlance.translators.local import is_local_model

logger = logging.getLogger(__name__)

# Providers that read Anthropic's `cache_control` marker on a content block (PAR-175).
CACHE_CONTROL_PROVIDERS = frozenset({"anthropic"})


class LiteLLMChatModel:
    """Calls ``litellm.completion`` with deterministic settings."""

    def __init__(
        self,
        model: str,
        *,
        temperature: float = 0.0,
        timeout_seconds: float = 60.0,
        num_retries: int = 2,
        api_base: str | None = None,
        usd_per_1k_input_tokens: float | None = None,
        usd_per_1k_output_tokens: float | None = None,
        completion_kwargs: dict[str, Any] | None = None,
        prompt_cache: bool = False,
    ) -> None:
        self.name = model
        self._temperature = temperature
        self._timeout = timeout_seconds
        self._num_retries = num_retries
        self._api_base = api_base
        # Used only when LiteLLM has no price for the model (e.g. a local server).
        self._rates = (usd_per_1k_input_tokens, usd_per_1k_output_tokens)
        # Extra litellm.completion arguments, e.g. {"mock_response": ...} in tests.
        self._extra = completion_kwargs or {}
        # PAR-175: mark the system message as a cache breakpoint, so a document's
        # translate.v2 prefix (the same for all its items) is read from the provider's
        # cache. Only for providers that support the marker; a system message under the
        # model's minimum (512 tokens on the 5.5 models, so every translate.v1 prompt)
        # is simply not cached, at no extra cost.
        self._cache_system = prompt_cache and supports_cache_control(model)

    def complete(self, system: str, user: str) -> ChatCompletion:
        kwargs: dict[str, Any] = dict(self._extra)
        if self._api_base:
            kwargs["api_base"] = self._api_base
        response = litellm.completion(
            model=self.name,
            messages=[
                {"role": "system", "content": self._system_content(system)},
                {"role": "user", "content": user},
            ],
            temperature=self._temperature,
            timeout=self._timeout,
            num_retries=self._num_retries,
            # Some models reject parameters (e.g. only temperature=1 is allowed).
            # Drop them rather than fail; the requested temperature is still
            # recorded in eval manifests, so a non-deterministic run is visible.
            drop_params=True,
            **kwargs,
        )
        usage = getattr(response, "usage", None)
        input_tokens = getattr(usage, "prompt_tokens", 0) or 0
        output_tokens = getattr(usage, "completion_tokens", 0) or 0
        cache_read, cache_write = _cache_tokens(usage)
        # completion_cost already prices cache reads and writes where LiteLLM knows them.
        cost, pricing = self._price(response, input_tokens, output_tokens)
        return ChatCompletion(
            text=response.choices[0].message.content or "",
            model=getattr(response, "model", None) or self.name,
            usage=Usage(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cache_read_input_tokens=cache_read,
                cache_creation_input_tokens=cache_write,
                cost_usd=cost,
                pricing=pricing,
            ),
        )

    def _system_content(self, system: str) -> str | list[dict[str, Any]]:
        if not self._cache_system:
            return system
        return [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]

    def _price(
        self, response: Any, input_tokens: int, output_tokens: int
    ) -> tuple[float | None, Pricing]:
        """LiteLLM's price; else the configured rates; else not priced."""
        cost = _provider_cost(response)
        # LiteLLM lists some Ollama models at 0.0. That is a placeholder, not a
        # price: running the model still costs hardware and power.
        if cost is not None and not (cost == 0.0 and is_local_model(self.name)):
            return cost, "provider"
        input_rate, output_rate = self._rates
        if input_rate is None and output_rate is None:
            return None, "not priced"
        tokens_cost = input_tokens * (input_rate or 0.0) + output_tokens * (output_rate or 0.0)
        return tokens_cost / 1000, "configured"


def supports_cache_control(model: str) -> bool:
    """True when ``model``'s provider reads a `cache_control` marker (Anthropic)."""
    try:
        provider = litellm.get_llm_provider(model)[1]
    except Exception:  # an unknown provider prefix: never send the marker
        return False
    return provider in CACHE_CONTROL_PROVIDERS


def _cache_tokens(usage: Any) -> tuple[int, int]:
    """(read, written) cached input tokens from LiteLLM's usage; (0, 0) when the provider
    reports none. Anthropic responses carry cache_read_input_tokens and
    cache_creation_input_tokens; OpenAI-compatible ones only prompt_tokens_details."""
    details = getattr(usage, "prompt_tokens_details", None)
    read = getattr(usage, "cache_read_input_tokens", None)
    if read is None:
        read = getattr(details, "cached_tokens", None)
    written = getattr(usage, "cache_creation_input_tokens", None)
    return int(read or 0), int(written or 0)


def _provider_cost(response: Any) -> float | None:
    """Cost from LiteLLM's price table; None for models it has no price for."""
    try:
        return float(litellm.completion_cost(completion_response=response))
    except Exception:  # unknown model / local server: cost is genuinely unknown
        logger.debug("No price available for this model", exc_info=True)
        return None
