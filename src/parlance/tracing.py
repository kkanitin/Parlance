"""Tracing hook: every pipeline stage runs inside ``tracer.span(name, **attrs)``.

`NoopTracer` is the default. `build_tracer` returns a `LangfuseTracer`
(``langfuse`` extra) when the Langfuse keys are set, so tracing needs no
pipeline changes and the core install never imports Langfuse.

Span attributes are metadata only (names, counts, tokens, cost). Customer text
goes through `Span.record_content`, which a tracer drops unless content
tracing is switched on.
"""

from collections.abc import Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from typing import Any, Literal, Protocol

from parlance.config import Settings
from parlance.models import Usage

# "generation" marks the model call, so a tracer can show its model, tokens and cost.
SpanKind = Literal["span", "generation"]


class TracingConfigError(RuntimeError):
    """Langfuse is configured but cannot be used (half the keys, or the extra is missing)."""


class Span(Protocol):
    """Handle to an open span; lets a stage add attributes once it knows them."""

    def update(self, **attrs: Any) -> None:
        """Add or overwrite attributes on this span."""
        ...

    def record_usage(self, model: str, usage: Usage) -> None:
        """Model, tokens and cost of the call this span timed."""
        ...

    def record_content(self, *, input: Any = None, output: Any = None) -> None:
        """Text this stage read and wrote. Customer data: a tracer drops it unless
        content tracing is switched on (``PARLANCE_TRACE_CONTENT``)."""
        ...


class Tracer(Protocol):
    """Records named spans with attributes. Spans opened inside a span are its children;
    a span opened outside any span starts a new trace."""

    def span(
        self, name: str, *, kind: SpanKind = "span", **attrs: Any
    ) -> AbstractContextManager[Span]:
        """Context manager timing one stage."""
        ...

    def trace_attributes(
        self,
        *,
        session_id: str | None = None,
        tags: Sequence[str] = (),
        metadata: Mapping[str, str] | None = None,
    ) -> AbstractContextManager[None]:
        """Attributes for every trace started inside this block on the current thread
        (an eval run tags its traces with the run and item id this way)."""
        ...

    def flush(self) -> None:
        """Send buffered spans now (end of a CLI command or eval run)."""
        ...


class _NoopSpan:
    def update(self, **attrs: Any) -> None:
        pass

    def record_usage(self, model: str, usage: Usage) -> None:
        pass

    def record_content(self, *, input: Any = None, output: Any = None) -> None:
        pass


class NoopTracer:
    """Default tracer: does nothing."""

    @contextmanager
    def span(self, name: str, *, kind: SpanKind = "span", **attrs: Any) -> Iterator[Span]:
        yield _NoopSpan()

    @contextmanager
    def trace_attributes(
        self,
        *,
        session_id: str | None = None,
        tags: Sequence[str] = (),
        metadata: Mapping[str, str] | None = None,
    ) -> Iterator[None]:
        yield

    def flush(self) -> None:
        pass


class RecordingTracer(NoopTracer):
    """Keeps span names in memory; handy in tests."""

    def __init__(self) -> None:
        self.spans: list[str] = []

    @contextmanager
    def span(self, name: str, *, kind: SpanKind = "span", **attrs: Any) -> Iterator[Span]:
        self.spans.append(name)
        yield _NoopSpan()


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
    from parlance.langfuse_tracer import create_langfuse_tracer  # noqa: PLC0415

    return create_langfuse_tracer(
        public_key,
        secret_key.get_secret_value(),
        settings.langfuse_host,
        content=settings.trace_content,
    )
