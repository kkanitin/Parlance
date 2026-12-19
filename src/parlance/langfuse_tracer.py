"""`Tracer` that sends pipeline spans to Langfuse (``uv sync --extra langfuse``).

Imported only when the Langfuse keys are set (`parlance.tracing.build_tracer`).
The ``langfuse`` package itself is imported only in `create_langfuse_tracer`,
so this module and its tests work without the extra.
"""

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from typing import Any, Protocol, cast

from parlance.models import Usage
from parlance.tracing import DetachedSpansOff, Span, SpanKind, TracingConfigError

INSTALL_HINT = "uv sync --extra langfuse"


class LangfuseObservation(Protocol):
    """The part of a Langfuse span/generation object the tracer uses."""

    def update(self, **kwargs: Any) -> Any: ...


class LangfuseClient(Protocol):
    """The part of ``langfuse.Langfuse`` the tracer uses (a fake in tests)."""

    def start_as_current_observation(
        self, **kwargs: Any
    ) -> AbstractContextManager[LangfuseObservation]: ...

    def flush(self) -> None: ...


# ``langfuse.propagate_attributes``: trace attributes for observations started inside it.
PropagateAttributes = Callable[..., AbstractContextManager[Any]]


def usage_details(usage: Usage) -> dict[str, int]:
    """Langfuse usage types. Langfuse sums them for the total, so ``input`` is only the
    uncached part (`Usage.input_tokens` already includes cache reads and writes)."""
    details = {"input": usage.uncached_input_tokens, "output": usage.output_tokens}
    if usage.cache_read_input_tokens:
        details["cache_read_input_tokens"] = usage.cache_read_input_tokens
    if usage.cache_creation_input_tokens:
        details["cache_creation_input_tokens"] = usage.cache_creation_input_tokens
    return details


def _present(attrs: dict[str, Any]) -> dict[str, Any]:
    """Attributes without the unset (None) ones, which would only clutter the trace."""
    return {key: value for key, value in attrs.items() if value is not None}


class _LangfuseSpan:
    def __init__(self, observation: LangfuseObservation, content: bool) -> None:
        self._observation = observation
        self._content = content

    def update(self, **attrs: Any) -> None:
        metadata = _present(attrs)
        if metadata:
            self._observation.update(metadata=metadata)

    def record_usage(self, model: str, usage: Usage) -> None:
        cost = {} if usage.cost_usd is None else {"cost_details": {"total": usage.cost_usd}}
        self._observation.update(model=model, usage_details=usage_details(usage), **cost)

    def record_content(self, *, input: Any = None, output: Any = None) -> None:
        if self._content:
            self._observation.update(**_present({"input": input, "output": output}))

    def record_error(self, exc: Exception) -> None:
        # Provider errors can echo the request, so the message is content too.
        cause = f" ({type(exc.__cause__).__name__})" if exc.__cause__ is not None else ""
        message = f"{type(exc).__name__}: {exc}" if self._content else type(exc).__name__ + cause
        self._observation.update(level="ERROR", status_message=message)


class LangfuseTracer(DetachedSpansOff):
    """Each `span` becomes a Langfuse observation; nested spans nest (OpenTelemetry context).

    Attributes go to the observation's metadata; a ``generation`` span also
    gets the model, token usage and cost (our cost, so Langfuse does not
    re-price it). Thread-safe: the current span is kept per thread, so
    concurrent eval items never share a parent.

    With ``content=False`` (the default) no customer text is sent: input and
    output are dropped, and a failing stage reports only its exception type,
    because the exception never reaches Langfuse's own error recording.
    """

    def __init__(
        self,
        client: LangfuseClient,
        propagate_attributes: PropagateAttributes,
        *,
        content: bool = False,
    ) -> None:
        self._client = client
        self._propagate = propagate_attributes
        self._content = content

    @contextmanager
    def span(self, name: str, *, kind: SpanKind = "span", **attrs: Any) -> Iterator[Span]:
        error: Exception | None = None
        with self._client.start_as_current_observation(
            name=name, as_type=kind, metadata=_present(attrs) or None
        ) as observation:
            span = _LangfuseSpan(observation, self._content)
            try:
                yield span
            except Exception as exc:
                span.record_error(exc)
                error = exc
        if error is not None:
            raise error

    @contextmanager
    def trace_attributes(
        self,
        *,
        session_id: str | None = None,
        tags: Sequence[str] = (),
        metadata: Mapping[str, str] | None = None,
    ) -> Iterator[None]:
        with self._propagate(
            session_id=session_id, tags=list(tags) or None, metadata=dict(metadata or {}) or None
        ):
            yield

    def flush(self) -> None:
        self._client.flush()


def create_langfuse_tracer(
    public_key: str, secret_key: str, host: str | None, *, content: bool = False
) -> LangfuseTracer:
    """A tracer on a real Langfuse client; TracingConfigError if the extra is not installed."""
    try:
        from langfuse import Langfuse, is_langfuse_span, propagate_attributes  # noqa: PLC0415
    except ImportError as exc:
        raise TracingConfigError(
            f"LANGFUSE_PUBLIC_KEY/LANGFUSE_SECRET_KEY are set but Langfuse is not installed; "
            f"run `{INSTALL_HINT}` or unset the keys"
        ) from exc
    # The real signatures are richer than our Protocols (keyword-only, Literal types); casts
    # keep strict mypy giving the same answer with and without the extra installed.
    # Export only our own spans: Langfuse's default also exports other libraries' GenAI
    # spans (an instrumented LLM SDK would send prompts, ignoring `content`).
    client = cast(
        LangfuseClient,
        Langfuse(
            public_key=public_key,
            secret_key=secret_key,
            base_url=host,
            should_export_span=is_langfuse_span,
        ),
    )
    return LangfuseTracer(client, cast(PropagateAttributes, propagate_attributes), content=content)
