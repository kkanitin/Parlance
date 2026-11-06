"""Unit tests must not touch the network: any non-loopback socket connect fails.

Loopback is allowed because the asyncio event loop (used by FastAPI's
TestClient) connects an internal socket pair on 127.0.0.1 on Windows.
"""

import socket
from collections.abc import Iterator
from typing import Any

import pytest

_LOOPBACK = {"127.0.0.1", "::1", "localhost"}


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    real_connect = socket.socket.connect

    def guard(self: socket.socket, address: Any) -> None:
        host = address[0] if isinstance(address, tuple) else None
        if host is not None and host not in _LOOPBACK:
            raise RuntimeError(f"Network access in a unit test: {address!r}")
        real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guard)
    yield
