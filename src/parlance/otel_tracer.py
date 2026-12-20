"""OpenTelemetry tracing to an OTLP backend such as Jaeger (PAR-216, ``otel`` extra).

`OtelTracer` turns every pipeline span into an OpenTelemetry span:

- Span names are the pipeline's (`translate`, `model_call`, `post_check`, `critique`,
  `refine`, `naturalize`, `quality_estimate`...), each with a `parlance.stage` attribute
  (`retrieve`, `translate`, `critique`, `refine`, `naturalize`, `quality`, `check`;
  `judge` for the scorer). An eval
  run adds a `document` span per (variant, document, direction) and an `item` span per
  test item under it, so a trace reads document → item → translate → stages.
- Attributes are metadata only, under `parlance.*`; a model call follows the GenAI
  semantic conventions (`gen_ai.request.model`, `gen_ai.usage.input_tokens`...) and adds
  `parlance.cost_usd`. **No text, ever**: `record_content` is dropped whatever
  `PARLANCE_TRACE_CONTENT` says, and a failing stage records its exception *type* only
  (provider errors echo the request), never the message or a stack trace.
- `create_otel_tracer` builds one process-wide `TracerProvider` (an OTLP/HTTP exporter,
  batched) and instruments the HTTP client (httpx: the provider calls) and Postgres
  (psycopg). `instrument_api` adds the FastAPI server spans. None of them records
  bodies; the exporter is wrapped in `otel_scrub.ScrubbingSpanExporter`, which takes
  the instrumented libraries' error messages, the caller's address, headers and URL
  queries out of every span before it is sent.

Traces are for debugging. The official latency and cost numbers are the run's
(`speed.json`, the experiment record): an eval never depends on a tracing backend.
"""

import logging
import os
import threading
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from typing import TYPE_CHECKING, Any, cast

from opentelemetry import context as otel_context
from opentelemetry import trace
from opentelemetry.trace import SpanKind as OtelSpanKind
from opentelemetry.trace import Status, StatusCode

from parlance import __version__
from parlance.config import Settings
from parlance.models import Usage
from parlance.pipeline.timing import STAGE_OF_SPAN
from parlance.tracing import Span, SpanHandle, SpanKind, TracingConfigError

if TYPE_CHECKING:
    from fastapi import FastAPI
    from opentelemetry.sdk.trace import TracerProvider

logger = logging.getLogger(__name__)

INSTALL_HINT = "uv sync --extra otel"
# Spans outside the pipeline's stages: the scorer's (`eval-score`) is the judge.
STAGE_OF_OTHER_SPAN = {"score": "judge"}
_Primitive = str | bool | int | float
# A backend that is down costs a command ending at most about this long, not the
# exporter's default retries (see `otlp_provider`).
FLUSH_TIMEOUT_MILLIS = 3_000
EXPORT_TIMEOUT_SECONDS = 2.0
_TIMEOUT_VARIABLES = {"OTEL_EXPORTER_OTLP_TIMEOUT", "OTEL_EXPORTER_OTLP_TRACES_TIMEOUT"}
_TRACE_ATTRIBUTES: ContextVar[Mapping[str, _Primitive] | None] = ContextVar(
    "parlance_otel_trace_attributes", default=None
)


def attributes(values: Mapping[str, Any], prefix: str = "parlance.") -> dict[str, Any]:
    """OpenTelemetry attributes from span keyword arguments: primitives and lists of them.

    A plain name gets ``prefix`` (``mode`` -> ``parlance.mode``); a dotted one is kept
    (``gen_ai.usage.input_tokens``). None is dropped, a dict is flattened one level
    (``annotations_by_category.fluency``), anything else becomes its string.
    """
    result: dict[str, Any] = {}
    for key, value in values.items():
        name = key if "." in key else prefix + key
        if value is None:
            continue
        if isinstance(value, _Primitive):
            result[name] = value
        elif isinstance(value, Mapping):
            for inner, item in value.items():
                if isinstance(item, _Primitive):
                    result[f"{name}.{inner}"] = item
        elif isinstance(value, Sequence):
            result[name] = [v if isinstance(v, _Primitive) else str(v) for v in value]
        else:
            result[name] = str(value)
    return result


def usage_attributes(model: str, usage: Usage) -> dict[str, Any]:
    """GenAI semantic convention attributes of one model call, and our cost.

    The provider is the LiteLLM prefix (``openai/gpt-4o`` -> ``openai``), left out for a
    bare model name rather than guessed.
    """
    provider, separator, _ = model.partition("/")
    values: dict[str, Any] = {
        "gen_ai.operation.name": "chat",
        "gen_ai.request.model": model,
        "gen_ai.usage.input_tokens": usage.input_tokens,
        "gen_ai.usage.output_tokens": usage.output_tokens,
        "gen_ai.usage.cache_read.input_tokens": usage.cache_read_input_tokens,
        "gen_ai.usage.cache_creation.input_tokens": usage.cache_creation_input_tokens,
    }
    if separator:
        values["gen_ai.provider.name"] = provider
    if usage.cost_usd is not None:
        values["parlance.cost_usd"] = usage.cost_usd
    if usage.pricing is not None:
        values["parlance.pricing"] = usage.pricing
    return values


class _OtelSpan:
    """The `Span` a pipeline stage gets: attributes and usage, never content."""

    def __init__(self, span: trace.Span) -> None:
        self._span = span

    def update(self, **attrs: Any) -> None:
        self._span.set_attributes(attributes(attrs))

    def record_usage(self, model: str, usage: Usage) -> None:
        self._span.set_attributes(usage_attributes(model, usage))

    def record_content(self, *, input: Any = None, output: Any = None) -> None:
        """Dropped: no source, translation, prompt or completion goes to OpenTelemetry."""


class _OtelHandle:
    """A `SpanHandle`: a span ended by `end()`, which may run on another thread."""

    def __init__(self, span: trace.Span) -> None:
        self.span = span

    def update(self, **attrs: Any) -> None:
        self.span.set_attributes(attributes(attrs))

    def end(self) -> None:
        self.span.end()


class OtelTracer:
    """`Tracer` on an OpenTelemetry `TracerProvider` (see the module docstring).

    Thread-safe: the current span is OpenTelemetry's context, which is per thread, and
    `trace_attributes` keeps its attributes in a context variable.
    """

    def __init__(self, provider: "TracerProvider") -> None:
        self._provider = provider
        self._tracer = provider.get_tracer("parlance", __version__)

    def _start_attributes(self, name: str, attrs: Mapping[str, Any]) -> dict[str, Any]:
        stage = STAGE_OF_SPAN.get(name) or STAGE_OF_OTHER_SPAN.get(name)
        return {  # a span's own `stage` wins (the scorer's critique is the judge)
            **(_TRACE_ATTRIBUTES.get() or {}),
            **({"parlance.stage": stage} if stage else {}),
            **attributes(attrs),
        }

    @contextmanager
    def span(self, name: str, *, kind: SpanKind = "span", **attrs: Any) -> Iterator[Span]:
        with self._tracer.start_as_current_span(
            name,
            kind=OtelSpanKind.CLIENT if kind == "generation" else OtelSpanKind.INTERNAL,
            attributes=self._start_attributes(name, attrs),
            # The SDK would record the exception's message and stack trace; a provider
            # error echoes the request, so only the type is kept (below).
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            try:
                yield _OtelSpan(span)
            except Exception as exc:
                _record_error(span, exc)
                raise

    @contextmanager
    def trace_attributes(
        self,
        *,
        session_id: str | None = None,
        tags: Sequence[str] = (),
        metadata: Mapping[str, str] | None = None,
    ) -> Iterator[None]:
        values: dict[str, _Primitive] = dict(_TRACE_ATTRIBUTES.get() or {})
        if session_id is not None:
            values["session.id"] = session_id
        if tags:
            values["parlance.tags"] = ",".join(tags)
        values.update(attributes(metadata or {}))
        token = _TRACE_ATTRIBUTES.set(values)
        try:
            yield
        finally:
            _TRACE_ATTRIBUTES.reset(token)

    def start_span(
        self, name: str, *, parent: SpanHandle | None = None, **attrs: Any
    ) -> SpanHandle:
        # Without a parent, an empty context: the span starts a new trace, whatever is
        # current on this thread.
        parent_context = (
            trace.set_span_in_context(parent.span)
            if isinstance(parent, _OtelHandle)
            else otel_context.Context()
        )
        span = self._tracer.start_span(
            name,
            context=parent_context,
            attributes=self._start_attributes(name, attrs),
            record_exception=False,
            set_status_on_exception=False,
        )
        return _OtelHandle(span)

    @contextmanager
    def within(self, handle: SpanHandle) -> Iterator[None]:
        if not isinstance(handle, _OtelHandle):
            yield
            return
        token = otel_context.attach(trace.set_span_in_context(handle.span))
        try:
            yield
        finally:
            otel_context.detach(token)

    def flush(self) -> None:
        self._provider.force_flush(FLUSH_TIMEOUT_MILLIS)


def _record_error(span: trace.Span, exc: Exception) -> None:
    span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
    span.set_attribute("error.type", type(exc).__name__)
    if exc.__cause__ is not None:
        span.set_attribute("parlance.error_cause", type(exc.__cause__).__name__)


def create_otel_tracer(settings: Settings) -> OtelTracer:
    """A tracer on the process-wide provider; TracingConfigError without the extra."""
    endpoint = settings.otel_traces_endpoint
    if endpoint is None:
        raise TracingConfigError("OpenTelemetry tracing needs OTEL_EXPORTER_OTLP_ENDPOINT")
    tracer = OtelTracer(otlp_provider(endpoint, settings.otel_service_name))
    # LiteLLM writes no OpenTelemetry spans of its own here (no `otel` callback is set), but
    # if one is ever added it must not record prompts or completions either.
    import litellm  # noqa: PLC0415

    litellm.turn_off_message_logging = True
    return tracer


@lru_cache(maxsize=1)
def otlp_provider(endpoint: str, service_name: str) -> "TracerProvider":
    """One provider per process: an OTLP/HTTP exporter, batched, set as the global one, and
    the HTTP client and Postgres instrumented on it.

    The exporter gives up after `EXPORT_TIMEOUT_SECONDS` unless OTEL_EXPORTER_OTLP_TIMEOUT
    says otherwise: its own default (10 s, with retries) would hold every CLI command up
    that long at exit when the backend is down.
    """
    try:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import (  # noqa: PLC0415
            OTLPSpanExporter,
        )
        from opentelemetry.sdk.resources import Resource  # noqa: PLC0415
        from opentelemetry.sdk.trace import TracerProvider  # noqa: PLC0415
        from opentelemetry.sdk.trace.export import BatchSpanProcessor  # noqa: PLC0415

        from parlance.otel_scrub import ScrubbingSpanExporter  # noqa: PLC0415
    except ImportError as exc:
        raise TracingConfigError(
            "OTEL_EXPORTER_OTLP_ENDPOINT is set but the OpenTelemetry exporter is not "
            f"installed; run `{INSTALL_HINT}` or unset it"
        ) from exc
    resource = Resource.create({"service.name": service_name, "service.version": __version__})
    provider = TracerProvider(resource=resource)
    timeout = None if _TIMEOUT_VARIABLES & set(os.environ) else EXPORT_TIMEOUT_SECONDS
    exporter = OTLPSpanExporter(endpoint=endpoint, timeout=timeout)
    provider.add_span_processor(BatchSpanProcessor(ScrubbingSpanExporter(exporter)))
    trace.set_tracer_provider(provider)
    instrument_clients(provider)
    return provider


_instrumented = threading.Lock()


def instrument_clients(provider: "TracerProvider") -> None:
    """Trace httpx requests (model and machine translation calls) and Postgres queries.

    Recorded: the URL without its query, method and status; the SQL statement with its
    placeholders (parameter values are not captured). No body, no header. Postgres is
    traced at the driver (psycopg), so only connections opened after this call are: the
    engine's pooled connections are closed here, and the next query opens a traced one
    (an eval reads the glossary before it builds its tracer).
    """
    with _instrumented:
        try:
            from opentelemetry.instrumentation.httpx import (  # noqa: PLC0415
                HTTPXClientInstrumentor,
            )
            from opentelemetry.instrumentation.psycopg import (  # noqa: PLC0415
                PsycopgInstrumentor,
            )
        except ImportError:
            logger.warning("OpenTelemetry instrumentations missing; run `%s`", INSTALL_HINT)
            return
        httpx = HTTPXClientInstrumentor()
        if not httpx.is_instrumented_by_opentelemetry:
            httpx.instrument(
                tracer_provider=provider,
                request_hook=strip_query,
                async_request_hook=async_strip_query,
            )
        psycopg = PsycopgInstrumentor()
        if not psycopg.is_instrumented_by_opentelemetry:
            psycopg.instrument(tracer_provider=provider, capture_parameters=False)
            drop_pooled_connections()


def drop_pooled_connections() -> None:
    """Close the idle connections of the process's engine, if it has been built."""
    from parlance.db import get_engine  # noqa: PLC0415

    if get_engine.cache_info().currsize:
        get_engine().dispose()


# The URL attributes the httpx instrumentation sets (old and new HTTP conventions).
_URL_ATTRIBUTES = ("url.full", "http.url")


def strip_query(span: trace.Span, request: Any) -> None:
    """Drop the query from a traced request's URL: some providers take their API key as
    ``?key=``, which the instrumentation's own redaction keeps. The user name and password
    go too (the instrumentation masks them; this must not put them back). Only the URL
    attributes the instrumentation set are replaced. The exporter scrubs URLs again
    (`otel_scrub`); this keeps a key out of the span while it is still in memory."""
    from parlance.otel_scrub import bare_url  # noqa: PLC0415 - the SDK: the otel extra

    if not span.is_recording():
        return
    bare = bare_url(str(request[1]))
    recorded = getattr(span, "attributes", None) or {}
    for name in _URL_ATTRIBUTES:
        if name in recorded:
            span.set_attribute(name, bare)


async def async_strip_query(span: trace.Span, request: Any) -> None:
    strip_query(span, request)


def instrument_api(app: "FastAPI", settings: Settings | None = None) -> None:
    """FastAPI server spans when OpenTelemetry tracing is configured.

    Called when the app module is imported: middleware cannot be added once the app has
    started, so the lifespan is too late. Does nothing without an endpoint, and never
    fails the import: a configuration error or a missing extra is reported when the app
    builds its tracer at start-up.
    """
    try:
        # Not `get_settings()`: filling its cache at import would freeze whatever the
        # environment holds then (in tests, before fixtures blank the tracing keys).
        settings = settings or Settings()
        endpoint = settings.otel_traces_endpoint
        if endpoint is None:
            return
        instrument_app(app, otlp_provider(endpoint, settings.otel_service_name))
    except (ImportError, TracingConfigError, ValueError):
        return


def instrument_app(app: "FastAPI", provider: "TracerProvider") -> None:
    """Server spans for ``app``: method, route and status; no body, no header; static
    files and the per-message ASGI spans left out."""
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor  # noqa: PLC0415

    FastAPIInstrumentor.instrument_app(
        app,
        tracer_provider=cast(Any, provider),
        excluded_urls="/ui/static/.*",
        exclude_spans=["receive", "send"],
    )
