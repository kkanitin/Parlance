"""Document summary: one call per document and direction (PAR-171).

Before a document's segments are translated, the translator model reads the source text
and writes a short brief (purpose, parties, register) with
`parlance/prompts/summarize_document.v<n>.md`. The brief goes into each segment's prompt
as context (the `summary` feature, PAR-173).

Rules:

- **Long documents are truncated, not chunked.** Only the first `SUMMARY_SOURCE_CHARS`
  characters are sent, cut back to the last whitespace, and the prompt says the text is
  the beginning of a longer document. Purpose and parties are stated at the start of a
  contract, act or letter, and chunked summaries would cost a call per chunk.
- **The answer is capped** at `SUMMARY_MAX_CHARS` (cut at the last whitespace), so a
  model that ignores the word limit cannot inflate every later prompt.
- **Cached by document**: key is the text's SHA-256, the direction, the chat model and
  the template id. Retries and the eval's items of one document reuse the first answer;
  a cache hit returns `Usage()` (no call), so only the first caller pays.
- **Failure is not fatal**: a failed call or an empty answer gives `text=None` and
  `SUMMARY_FAILED_WARNING` (error type only); translation runs without a summary. Failures
  are not cached. A rate limit is raised, so the caller's retry applies.
"""

import hashlib
import time
from importlib.resources.abc import Traversable

from pydantic import BaseModel, Field

from parlance.document_context.cache import OnceCache
from parlance.models import Usage
from parlance.pipeline.prompt_builder import PromptTemplate
from parlance.profiles import LanguageProfile
from parlance.translators.base import ChatModel, is_rate_limit

__all__ = [
    "SUMMARY_EMPTY_WARNING",
    "SUMMARY_FAILED_WARNING",
    "SUMMARY_MAX_CHARS",
    "SUMMARY_SOURCE_CHARS",
    "DocumentSummarizer",
    "DocumentSummary",
    "document_key",
]

SUMMARY_SOURCE_CHARS = 12_000
SUMMARY_MAX_CHARS = 800
SUMMARY_FAILED_WARNING = "document summary failed ({error}); translated without one"
SUMMARY_EMPTY_WARNING = "document summary was empty; translated without one"
TRUNCATION_NOTE = (
    "This is the beginning of a longer document ({shown} of {total} characters); "
    "summarise the whole document as far as this part shows it.\n\n"
)


class DocumentSummary(BaseModel):
    """The brief for one document and direction, or None when it could not be made."""

    text: str | None
    usage: Usage = Field(default_factory=Usage)  # this call's cost: empty on a cache hit
    # What the call that made it cost, kept on a cache hit: an eval charges it to every
    # variant that uses the summary, so variants on one model compare fairly (PAR-176).
    call_usage: Usage = Field(default_factory=Usage)
    model: str
    template_id: str
    cached: bool = False  # True: reused from an earlier call, `usage` is empty
    # Model requests the call that made it sent (a failed one included), kept on a cache
    # hit like `call_usage`; and this caller's time in that call, 0 on a cache hit (time
    # spent waiting for another caller's call is not in it).
    calls: int = 0
    elapsed_ms: float = 0.0
    truncated: bool = False
    warnings: list[str] = Field(default_factory=list)

    @property
    def reusable(self) -> bool:
        """Kept in the cache for later callers: a failed or empty brief is not."""
        return self.text is not None


def document_key(text: str) -> str:
    """The document part of a cache key: the SHA-256 of its source text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _cut(text: str, limit: int) -> str:
    """``text`` cut to at most ``limit`` characters, at the last whitespace when there is one."""
    if len(text) <= limit:
        return text
    head = text[:limit]
    space = max(head.rfind(" "), head.rfind("\n"))
    return (head[:space] if space > 0 else head).rstrip()


class DocumentSummarizer:
    """Summarises documents with the chat model passed in; one call per document."""

    def __init__(self, prompts_dir: Traversable, version: str = "v1") -> None:
        self._template = PromptTemplate(prompts_dir / f"summarize_document.{version}.md")
        self._cache: OnceCache[DocumentSummary] = OnceCache()

    @property
    def template_id(self) -> str:
        return self._template.template_id

    def summarize(
        self,
        chat: ChatModel,
        text: str,
        source: LanguageProfile,
        target: LanguageProfile,
    ) -> DocumentSummary:
        """The brief for ``text`` (the whole document's source), from the cache when known."""
        key = (document_key(text), source.code, target.code, chat.name, self.template_id)
        summary, cached = self._cache.get(
            key,
            lambda: self._call(chat, text, source, target),
            keep=lambda s: s.reusable,
        )
        if not cached:
            return summary
        return summary.model_copy(update={"usage": Usage(), "cached": True, "elapsed_ms": 0.0})

    def _call(
        self, chat: ChatModel, text: str, source: LanguageProfile, target: LanguageProfile
    ) -> DocumentSummary:
        started = time.perf_counter()
        summary = self._request(chat, text, source, target)
        elapsed_ms = round((time.perf_counter() - started) * 1000, 3)
        return summary.model_copy(update={"calls": 1, "elapsed_ms": elapsed_ms})

    def _request(
        self, chat: ChatModel, text: str, source: LanguageProfile, target: LanguageProfile
    ) -> DocumentSummary:
        document = _cut(text.strip(), SUMMARY_SOURCE_CHARS)
        truncated = len(document) < len(text.strip())
        note = (
            TRUNCATION_NOTE.format(shown=len(document), total=len(text.strip()))
            if truncated
            else ""
        )
        names = {"source_name": source.name, "target_name": target.name}
        system = self._template.render("system", **names)
        user = self._template.render("user", truncation_note=note, document=document).strip()
        try:
            completion = chat.complete(system, user)
        except Exception as exc:  # provider SDKs raise many types
            if is_rate_limit(exc):
                raise
            warning = SUMMARY_FAILED_WARNING.format(error=type(exc).__name__)
            return self._result(None, chat.name, truncated, warnings=[warning])
        answer = _cut(completion.text.strip(), SUMMARY_MAX_CHARS)
        if not answer:
            return self._result(
                None, completion.model, truncated, completion.usage, [SUMMARY_EMPTY_WARNING]
            )
        return self._result(answer, completion.model, truncated, completion.usage)

    def _result(
        self,
        text: str | None,
        model: str,
        truncated: bool,
        usage: Usage | None = None,
        warnings: list[str] | None = None,
    ) -> DocumentSummary:
        return DocumentSummary(
            text=text,
            usage=usage or Usage(),
            call_usage=usage or Usage(),
            model=model,
            template_id=self.template_id,
            truncated=truncated,
            warnings=warnings or [],
        )
