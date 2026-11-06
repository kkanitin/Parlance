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

from parlance.models import Usage
from parlance.translators.base import ChatCompletion

logger = logging.getLogger(__name__)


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
        completion_kwargs: dict[str, Any] | None = None,
    ) -> None:
        self.name = model
        self._temperature = temperature
        self._timeout = timeout_seconds
        self._num_retries = num_retries
        self._api_base = api_base
        # Extra litellm.completion arguments, e.g. {"mock_response": ...} in tests.
        self._extra = completion_kwargs or {}

    def complete(self, system: str, user: str) -> ChatCompletion:
        kwargs: dict[str, Any] = dict(self._extra)
        if self._api_base:
            kwargs["api_base"] = self._api_base
        response = litellm.completion(
            model=self.name,
            messages=[
                {"role": "system", "content": system},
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
        return ChatCompletion(
            text=response.choices[0].message.content or "",
            model=getattr(response, "model", None) or self.name,
            usage=Usage(
                input_tokens=getattr(usage, "prompt_tokens", 0) or 0,
                output_tokens=getattr(usage, "completion_tokens", 0) or 0,
                cost_usd=_cost(response),
            ),
        )


def _cost(response: Any) -> float | None:
    """Cost from LiteLLM's price table; None for models it has no price for."""
    try:
        return float(litellm.completion_cost(completion_response=response))
    except Exception:  # unknown model / local server: cost is genuinely unknown
        logger.debug("No price available for this model", exc_info=True)
        return None
