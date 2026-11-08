"""Tracing hook: every pipeline stage runs inside ``tracer.span(name, **attrs)``.

`NoopTracer` is the default. `build_tracer` returns a `LangfuseTracer`
(``langfuse`` extra) when the Langfuse keys are set, so tracing needs no
pipeline changes and the core install never imports Langfuse.
"""

from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from typing import Any, Protocol

from parlance.config import Settings


class TracingConfigError(RuntimeError):
    """Langfuse is configured but cannot be used (half the keys, or the extra is missing)."""


class Span(Protocol):
    """Handle to an open span; lets a stage add attributes once it knows them."""

    def update(self, **attrs: Any) -> None:
        """Add or overwrite attributes on this span."""
        ...


class Tracer(Protocol):
    """Records named spans with attributes."""

    def span(self, name: str, **attrs: Any) -> AbstractContextManager[Span]:
        """Context manager timing one stage."""
        ...

    def flush(self) -> None:
        """Send buffered spans now (end of a CLI command or eval run)."""
        ...


class _NoopSpan:
    def update(self, **attrs: Any) -> None:
        pass


class NoopTracer:
    """Default tracer: does nothing."""

    @contextmanager
    def span(self, name: str, **attrs: Any) -> Iterator[Span]:
        yield _NoopSpan()

    def flush(self) -> None:
        pass


class RecordingTracer:
    """Keeps span names in memory; handy in tests."""

    def __init__(self) -> None:
        self.spans: list[str] = []

    @contextmanager
    def span(self, name: str, **attrs: Any) -> Iterator[Span]:
        self.spans.append(name)
        yield _NoopSpan()

    def flush(self) -> None:
        pass


def build_tracer(settings: Settings) -> Tracer:
    """`LangfuseTracer` when both Langfuse keys are set, else `NoopTracer`.

    Raises TracingConfigError when only one key is set, or when both are set
    but the ``langfuse`` extra is not installed.
    """
    public_key, secret_key = settings.langfuse_public_key, settings.langfuse_secret_key
    if public_key is None and secret_key is None:
        return NoopTracer()
    if public_key is None or secret_key is None:
        missing = "LANGFUSE_PUBLIC_KEY" if public_key is None else "LANGFUSE_SECRET_KEY"
        raise TracingConfigError(f"Langfuse tracing needs both keys; {missing} is not set")
    from parlance.langfuse_tracer import (  # noqa: PLC0415 (only with the extra)
        LangfuseTracer,
        create_langfuse_client,
    )

    return LangfuseTracer(create_langfuse_client(public_key, secret_key, settings.langfuse_host))
