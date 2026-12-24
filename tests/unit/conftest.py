"""Unit tests must not touch the network: any non-loopback socket connect fails.

Loopback is allowed because the asyncio event loop (used by FastAPI's
TestClient) connects an internal socket pair on 127.0.0.1 on Windows.

Every test also starts and ends with no FastAPI dependency override, so a test that
sets `app.dependency_overrides` cannot leak it into the next one (PAR-147).
"""

import socket
import sys
from collections.abc import Iterator
from typing import Any

import pytest

from parlance.config import get_settings

_LOOPBACK = {"127.0.0.1", "::1", "localhost"}


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    real_connect = socket.socket.connect

    def guard(self: socket.socket, address: Any) -> None:
        host = address[0] if isinstance(address, tuple) else None
        if host is not None and host not in _LOOPBACK:
            raise RuntimeError(f"Network access in a unit test: {address!r}")
        real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guard)


@pytest.fixture(autouse=True)
def _no_langfuse_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    """A developer's real Langfuse or OpenTelemetry settings (env or `.env`) must not turn
    tracing on in tests.

    Blank values win over `.env` and count as unset (`Settings._blank_is_unset`).
    """
    keys = (
        "LANGFUSE_PUBLIC_KEY",
        "LANGFUSE_SECRET_KEY",
        "LANGFUSE_HOST",
        "LANGFUSE_BASE_URL",
        "OTEL_EXPORTER_OTLP_ENDPOINT",  # OpenTelemetry tracing (PAR-216)
        "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
    )
    for name in keys:
        monkeypatch.setenv(name, "")
    monkeypatch.setenv("PARLANCE_TRACE_CONTENT", "false")


@pytest.fixture(autouse=True)
def _no_dependency_overrides() -> Iterator[None]:
    """Clear `app.dependency_overrides` after each test, whether it passed or failed.

    Looked up in `sys.modules`, so tests that never import the API do not load it.
    """
    yield
    api = sys.modules.get("parlance.api.app")
    if api is not None:
        api.app.dependency_overrides.clear()


@pytest.fixture
def translation_methods_on(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Turn on document and audio/video translation, which are off by default (PAR-246)."""
    monkeypatch.setenv("PARLANCE_DOCUMENT_TRANSLATION_ENABLED", "true")
    monkeypatch.setenv("PARLANCE_MEDIA_TRANSLATION_ENABLED", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
