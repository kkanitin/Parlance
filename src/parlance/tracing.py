"""Tracing hook. A Langfuse-backed tracer will implement this protocol later.

Every pipeline stage runs inside ``tracer.span(name, **attrs)`` so swapping in a
real tracer requires no pipeline changes.
"""

from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from typing import Any, Protocol


class Tracer(Protocol):
    """Records named spans with attributes."""

    def span(self, name: str, **attrs: Any) -> AbstractContextManager[None]:
        """Context manager timing one stage."""
        ...


class NoopTracer:
    """Default tracer: does nothing."""

    @contextmanager
    def span(self, name: str, **attrs: Any) -> Iterator[None]:
        yield


class RecordingTracer:
    """Keeps span names in memory; handy in tests."""

    def __init__(self) -> None:
        self.spans: list[str] = []

    @contextmanager
    def span(self, name: str, **attrs: Any) -> Iterator[None]:
        self.spans.append(name)
        yield
