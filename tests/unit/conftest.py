"""Unit tests must not touch the network: any outbound socket connect fails."""

import socket
from collections.abc import Iterator
from typing import Any

import pytest


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    def guard(self: socket.socket, address: Any) -> None:
        raise RuntimeError(f"Network access in a unit test: {address!r}")

    monkeypatch.setattr(socket.socket, "connect", guard)
    yield
