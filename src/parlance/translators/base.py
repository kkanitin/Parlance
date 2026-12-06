"""Translation back-ends.

Two shapes, because they take different inputs:
- `ChatModel`: an LLM that receives a built prompt (plain / glossary / full modes).
- `SegmentTranslator`: a machine-translation API that receives raw segments and
  no context (the Google and DeepL baselines).
"""

from typing import Protocol

from pydantic import BaseModel

from parlance.errors import RequestError
from parlance.models import Usage

RATE_LIMIT_STATUS = 429


class ChatCompletion(BaseModel):
    """Text plus accounting for one LLM call."""

    text: str
    model: str
    usage: Usage


class ChatModel(Protocol):
    """An LLM endpoint."""

    name: str

    def complete(self, system: str, user: str) -> ChatCompletion:
        """Single-turn completion."""
        ...


class SegmentTranslation(BaseModel):
    """Output of a machine-translation API for a list of segments."""

    texts: list[str]
    model: str
    usage: Usage


class UnsupportedDirectionError(RequestError):
    """A machine translator does not offer this language pair (PAR-203).

    Raised before any call. The pipeline passes it through unwrapped (an API 422), and an
    eval run records the item as unsupported rather than as an error.
    """


class SegmentTranslator(Protocol):
    """A context-free machine-translation API."""

    name: str

    def translate(
        self,
        segments: list[str],
        source_lang: str,
        target_lang: str,
        target_locale: str | None = None,
    ) -> SegmentTranslation:
        """Translate each segment independently, preserving order.

        ``target_locale`` is the locale the output is judged in (e.g. en-GB); a translator
        that offers no regional variants for ``target_lang`` ignores it.
        """
        ...


def is_rate_limit(exc: BaseException) -> bool:
    """True when ``exc`` or an exception it wraps carries HTTP status 429.

    LiteLLM's ``RateLimitError``, ``GoogleTranslateError`` and ``DeepLError`` set
    ``status_code``; the pipeline wraps them in ``ModelCallError``.
    """
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        if getattr(current, "status_code", None) == RATE_LIMIT_STATUS:
            return True
        seen.add(id(current))
        current = current.__cause__ or current.__context__
    return False
