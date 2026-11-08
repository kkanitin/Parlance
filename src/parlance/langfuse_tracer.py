"""`Tracer` that sends pipeline spans to Langfuse (``uv sync --extra langfuse``).

Imported only when the Langfuse keys are set (`parlance.tracing.build_tracer`).
The ``langfuse`` package itself is imported only in `create_langfuse_client`,
so this module and its tests work without the extra.
"""

from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from typing import Any, Protocol, cast

from parlance.tracing import Span, TracingConfigError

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


class _LangfuseSpan:
    def __init__(self, observation: LangfuseObservation) -> None:
        self._observation = observation

    def update(self, **attrs: Any) -> None:
        if attrs:
            self._observation.update(metadata=attrs)


class LangfuseTracer:
    """Each `span` becomes a Langfuse observation; nested spans nest (OpenTelemetry context).

    Attributes go to the observation's metadata. Thread-safe: the current span
    is kept per thread, so concurrent eval items never share a parent.
    """

    def __init__(self, client: LangfuseClient) -> None:
        self._client = client

    @contextmanager
    def span(self, name: str, **attrs: Any) -> Iterator[Span]:
        with self._client.start_as_current_observation(
            name=name, as_type="span", metadata=attrs or None
        ) as observation:
            yield _LangfuseSpan(observation)

    def flush(self) -> None:
        self._client.flush()


def create_langfuse_client(public_key: str, secret_key: str, host: str | None) -> LangfuseClient:
    """A real Langfuse client; TracingConfigError if the extra is not installed."""
    try:
        from langfuse import Langfuse  # noqa: PLC0415
    except ImportError as exc:
        raise TracingConfigError(
            f"LANGFUSE_PUBLIC_KEY/LANGFUSE_SECRET_KEY are set but Langfuse is not installed; "
            f"run `{INSTALL_HINT}` or unset the keys"
        ) from exc
    # The real signatures are richer than our Protocol (keyword-only, Literal types); a
    # cast keeps strict mypy giving the same answer with and without the extra installed.
    return cast(
        LangfuseClient, Langfuse(public_key=public_key, secret_key=secret_key, base_url=host)
    )
