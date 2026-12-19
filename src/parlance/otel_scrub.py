"""What leaves the process in an OpenTelemetry span: no text, no caller (PAR-216).

Parlance's own spans never record an error message (`OtelTracer`), but the instrumented
libraries keep their defaults: the psycopg (dbapi) and ASGI server spans record an
`exception` event with the message and stack trace, and an ERROR status whose description
is the message. A Postgres error echoes the failing row (glossary and translation memory
text) and a provider error echoes the request. The ASGI server spans also record the
caller's address and port and the User-Agent and Host headers.

`ScrubbingSpanExporter` wraps the real exporter, so every span is cleaned on its way out,
whichever library made it:

- `exception` events are dropped; an ERROR status keeps the exception type only;
- the caller and header attributes in `DROPPED_ATTRIBUTES` are dropped;
- URLs lose their query, fragment and user name and password (`url.query` is dropped).

Imports the OpenTelemetry SDK: only `otlp_provider` (the `otel` extra) and tests use it.
"""

from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from opentelemetry.sdk.trace import Event, ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from opentelemetry.trace import Status, StatusCode

# The caller's address and the request headers the HTTP server and client
# instrumentations record (old and new semantic conventions).
DROPPED_ATTRIBUTES = frozenset(
    {
        "client.address",
        "client.port",
        "http.client_ip",
        "http.host",
        "http.server_name",
        "http.user_agent",
        "net.peer.ip",
        "net.peer.port",
        "net.sock.peer.addr",
        "net.sock.peer.port",
        "network.peer.address",
        "network.peer.port",
        "url.query",
        "user_agent.original",
    }
)
# Full URLs, and the path with its query (`http.target`).
URL_ATTRIBUTES = frozenset({"url.full", "http.url"})
TARGET_ATTRIBUTES = frozenset({"http.target"})


def bare_url(url: str) -> str:
    """``url`` without its user name and password, query and fragment."""
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        port = parts.port
    except ValueError:  # not a URL we can read: keep nothing after the path
        return url.split("?", 1)[0].split("#", 1)[0]
    if ":" in host:  # an IPv6 literal
        host = f"[{host}]"
    netloc = f"{host}:{port}" if port is not None else host
    return urlunsplit((parts.scheme, netloc, parts.path, "", ""))


def _attributes(values: Mapping[str, Any]) -> dict[str, Any]:
    kept: dict[str, Any] = {}
    for name, value in values.items():
        if name in DROPPED_ATTRIBUTES:
            continue
        if isinstance(value, str) and name in URL_ATTRIBUTES:
            kept[name] = bare_url(value)
        elif isinstance(value, str) and name in TARGET_ATTRIBUTES:
            kept[name] = value.split("?", 1)[0].split("#", 1)[0]
        else:
            kept[name] = value
    return kept


def _error_type(span: ReadableSpan) -> str | None:
    """The span's exception type: its `error.type`, else its exception event's."""
    error_type = (span.attributes or {}).get("error.type")
    if isinstance(error_type, str):
        return error_type
    for event in span.events:
        if event.name == "exception":
            recorded = (event.attributes or {}).get("exception.type")
            if isinstance(recorded, str):
                return recorded.rsplit(".", 1)[-1]
    return None


def scrub(span: ReadableSpan) -> ReadableSpan:
    """``span`` as it may leave the process (see the module docstring)."""
    status = span.status
    if status.status_code is StatusCode.ERROR:
        status = Status(StatusCode.ERROR, _error_type(span))
    events = [
        Event(event.name, _attributes(event.attributes or {}), event.timestamp)
        for event in span.events
        if event.name != "exception"
    ]
    return ReadableSpan(
        name=span.name,
        context=span.context,
        parent=span.parent,
        resource=span.resource,
        attributes=_attributes(span.attributes or {}),
        events=events,
        links=span.links,
        kind=span.kind,
        status=status,
        start_time=span.start_time,
        end_time=span.end_time,
        instrumentation_scope=span.instrumentation_scope,
    )


class ScrubbingSpanExporter(SpanExporter):
    """Exports through ``inner`` every span `scrub`bed."""

    def __init__(self, inner: SpanExporter) -> None:
        self._inner = inner

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        return self._inner.export([scrub(span) for span in spans])

    def shutdown(self) -> None:
        self._inner.shutdown()

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        return self._inner.force_flush(timeout_millis)
