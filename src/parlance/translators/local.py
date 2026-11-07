"""Facts about local (self-hosted) LLM endpoints, for run manifests and pricing.

Nothing here changes how a model is called; `LiteLLMChatModel` does that.
"""

import logging
from typing import Any
from urllib.parse import urlsplit

import httpx

logger = logging.getLogger(__name__)

# LiteLLM provider prefixes that always mean a server you run yourself. An
# `openai/<model>` string with an `api_base` can be local too (LM Studio), but
# it can also be a cloud proxy, so it is not listed here.
LOCAL_PROVIDERS = frozenset({"ollama", "ollama_chat", "hosted_vllm", "lm_studio"})
OLLAMA_PROVIDERS = frozenset({"ollama", "ollama_chat"})
OLLAMA_DEFAULT_API_BASE = "http://localhost:11434"


def provider(model: str) -> str:
    """The LiteLLM provider prefix of ``model`` ("" when it has none)."""
    prefix, separator, _ = model.partition("/")
    return prefix if separator else ""


def is_local_model(model: str) -> bool:
    """Whether ``model`` names a provider that only runs on your own server."""
    return provider(model) in LOCAL_PROVIDERS


def endpoint_host(api_base: str | None) -> str | None:
    """``scheme://host[:port]`` of an endpoint: no credentials, path or query.

    None when no endpoint is configured (the provider's default is used).
    """
    if not api_base:
        return None
    parts = urlsplit(api_base)
    if not parts.hostname:
        return None
    host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    try:
        port = parts.port
    except ValueError:  # a malformed port: keep the host, drop the port
        port = None
    return f"{parts.scheme or 'http'}://{host}" + (f":{port}" if port else "")


def model_endpoint(model: str, api_base: str | None) -> str | None:
    """The endpoint a model is called at, for manifests: `endpoint_host` of its
    ``api_base``, or Ollama's default for an Ollama model without one. None for
    a cloud model on its provider's default endpoint."""
    if api_base:
        return endpoint_host(api_base)
    if provider(model) in OLLAMA_PROVIDERS:
        return endpoint_host(OLLAMA_DEFAULT_API_BASE)
    return None


def describe_local_model(
    model: str, api_base: str | None, client: httpx.Client | None = None
) -> dict[str, Any] | None:
    """Digest and quantization of an Ollama model, as the server reports them.

    Best effort, for the run manifest: returns None for other providers, when
    the server is unreachable or when it does not list the model.
    """
    if provider(model) not in OLLAMA_PROVIDERS:
        return None
    name = model.partition("/")[2]
    wanted = {name} if ":" in name else {name, f"{name}:latest"}
    base = (api_base or OLLAMA_DEFAULT_API_BASE).rstrip("/")
    try:
        if client is None:
            with httpx.Client(timeout=2.0) as own:
                response = own.get(f"{base}/api/tags")
        else:
            response = client.get(f"{base}/api/tags")
        response.raise_for_status()
        listed = response.json().get("models", [])
    except (httpx.HTTPError, ValueError):
        logger.debug("Could not read model details from %s", endpoint_host(base), exc_info=True)
        return None
    for entry in listed:
        if entry.get("name") in wanted or entry.get("model") in wanted:
            details = entry.get("details") or {}
            return {
                "name": entry.get("name"),
                "digest": entry.get("digest"),
                "quantization_level": details.get("quantization_level"),
                "parameter_size": details.get("parameter_size"),
                "format": details.get("format"),
            }
    return None
