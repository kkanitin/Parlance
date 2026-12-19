"""Tracing hook: every pipeline stage runs inside ``tracer.span(name, **attrs)``.

`NoopTracer` is the default. `build_tracer` returns a `LangfuseTracer`
(``langfuse`` extra) when the Langfuse keys are set, or an `OtelTracer` (``otel`` extra,
PAR-216) when an OTLP endpoint is set, so tracing needs no pipeline changes and the core
install never imports either SDK.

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


class SpanHandle(Protocol):
    """A span opened with `Tracer.start_span`: ended by `end()`, on any thread."""

    def update(self, **attrs: Any) -> None:
        """Add or overwrite attributes (metadata only, never text)."""
        ...

    def end(self) -> None:
        """End the span (once)."""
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

    def start_span(
        self, name: str, *, parent: SpanHandle | None = None, **attrs: Any
    ) -> SpanHandle:
        """A span that outlives a ``with`` block (an eval document, ended when its last item
        is done), as a child of ``parent`` or a new trace."""
        ...

    def within(self, handle: SpanHandle) -> AbstractContextManager[None]:
        """Spans opened in this block on the current thread are children of ``handle``."""
        ...

    def flush(self) -> None:
        """Send buffered spans now (end of a CLI command or eval run)."""
        ...


class _NoopHandle:
    def update(self, **attrs: Any) -> None:
        pass

    def end(self) -> None:
        pass


class DetachedSpansOff:
    """`start_span`/`within` that do nothing: a tracer whose traces stay one per call
    (Langfuse: one trace per translation, grouped by the run's session)."""

    def start_span(
        self, name: str, *, parent: SpanHandle | None = None, **attrs: Any
    ) -> SpanHandle:
        return _NoopHandle()

    @contextmanager
    def within(self, handle: SpanHandle) -> Iterator[None]:
        yield


class _NoopSpan:
    def update(self, **attrs: Any) -> None:
        pass

    def record_usage(self, model: str, usage: Usage) -> None:
        pass

    def record_content(self, *, input: Any = None, output: Any = None) -> None:
        pass


class NoopTracer(DetachedSpansOff):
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
    """`LangfuseTracer` when both Langfuse keys are set, `OtelTracer` when an OTLP endpoint
    is set (PAR-216), else `NoopTracer`.

    Raises TracingConfigError when only one Langfuse key is set, when both Langfuse and
    OpenTelemetry are configured, or when the chosen backend's extra is not installed.
    """
    public_key, secret_key = settings.langfuse_public_key, settings.langfuse_secret_key
    langfuse = public_key is not None or secret_key is not None
    if langfuse and settings.otel_traces_endpoint is not None:
        raise TracingConfigError(
            "both Langfuse (LANGFUSE_*_KEY) and OpenTelemetry (OTEL_EXPORTER_OTLP_*ENDPOINT) "
            "tracing are configured; set only one"
        )
    if settings.otel_traces_endpoint is not None:
        from parlance.otel_tracer import create_otel_tracer  # noqa: PLC0415

        return create_otel_tracer(settings)
    if not langfuse:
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
