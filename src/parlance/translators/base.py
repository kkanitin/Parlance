"""Translation back-ends.

Two shapes, because they take different inputs:
- `ChatModel`: an LLM that receives a built prompt (plain / glossary / full modes).
- `SegmentTranslator`: a machine-translation API that receives raw segments and
  no context (the Google baseline).
"""

from typing import Protocol

from pydantic import BaseModel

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


class SegmentTranslator(Protocol):
    """A context-free machine-translation API."""

    name: str

    def translate(
        self, segments: list[str], source_lang: str, target_lang: str
    ) -> SegmentTranslation:
        """Translate each segment independently, preserving order."""
        ...


def is_rate_limit(exc: BaseException) -> bool:
    """True when ``exc`` or an exception it wraps carries HTTP status 429.

    LiteLLM's ``RateLimitError`` and ``GoogleTranslateError`` both set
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
