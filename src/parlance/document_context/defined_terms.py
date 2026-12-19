"""Defined terms: one rendering per term the document defines (PAR-172).

The source profile finds the terms a document defines (`LanguageProfile.find_definitions`,
deterministic and per language, ADR 0004). Each gets one target rendering for the whole
document:

- **from the glossary** when the direction's approved glossary has that exact term
  (compared with the source profile's `normalize`). The glossary always wins: term
  checking and the needs-review flag are built on it, so a proposal never overrides it;
- **proposed** by the translator model otherwise: one call per document and direction
  with `parlance/prompts/propose_terms.v<n>.md`, the terms numbered and the text that
  defines each given for reference. A proposal that is one of the glossary's forbidden
  variants is dropped. Broken numbering or a failed call keeps no proposals (a warning),
  so the result is then the glossary terms only. A rate limit is raised.

Extraction runs on the whole document's source, never item by item. Results are cached
like the summary (`OnceCache`): document hash, direction, chat model, template and the
glossary used; a cache hit returns `Usage()`.
"""

import hashlib
import time
from collections.abc import Callable, Mapping, Sequence
from importlib.resources.abc import Traversable

from pydantic import BaseModel, Field

from parlance.document_context.cache import OnceCache
from parlance.document_context.summary import document_key
from parlance.models import DefinedTerm, GlossaryTerm, Usage
from parlance.pipeline.prompt_builder import PromptTemplate, parse_numbered_output
from parlance.profiles import LanguageProfile
from parlance.translators.base import ChatModel, is_rate_limit

__all__ = [
    "DEFINITION_EXCERPT_CHARS",
    "FORBIDDEN_PROPOSAL_WARNING",
    "GLOSSARY_OVERRIDE_WARNING",
    "PROPOSAL_FAILED_WARNING",
    "DefinedTerms",
    "DefinedTermsResolver",
    "merge_renderings",
]

DEFINITION_EXCERPT_CHARS = 300
PROPOSAL_FAILED_WARNING = "defined-term proposal unusable ({reason}); glossary terms only"
FORBIDDEN_PROPOSAL_WARNING = (
    "defined terms: {count} proposal(s) dropped (a forbidden variant in the glossary)"
)
GLOSSARY_OVERRIDE_WARNING = (
    "defined terms: {count} proposal(s) replaced by the glossary's approved translation"
)


class DefinedTerms(BaseModel):
    """The defined terms of one document and direction."""

    terms: list[DefinedTerm]
    found: list[str]  # every source term the profile found, rendered or not
    usage: Usage = Field(default_factory=Usage)  # this call's cost: empty on a cache hit
    call_usage: Usage = Field(default_factory=Usage)  # the proposal call's cost, kept on a hit
    model: str | None = None  # None when no proposal call was made
    template_id: str
    cached: bool = False
    proposal_failed: bool = False  # the proposal call failed or broke numbering; not cached
    # Model requests the proposal sent (0 when every term is in the glossary), kept on a
    # cache hit like `call_usage`; and this caller's time resolving them, 0 on a cache hit.
    calls: int = 0
    elapsed_ms: float = 0.0
    warnings: list[str] = Field(default_factory=list)

    @property
    def reusable(self) -> bool:
        """Kept in the cache for later callers: a failed proposal is not."""
        return not self.proposal_failed


def merge_renderings(
    found: Sequence[str],
    glossary: Mapping[str, str],
    proposals: Mapping[str, str],
    *,
    forbidden: frozenset[str] = frozenset(),
    normalize: Callable[[str], str] = str.casefold,
) -> tuple[list[DefinedTerm], list[str]]:
    """One `DefinedTerm` per found term that has a rendering; the glossary wins.

    ``glossary`` and ``proposals`` map a found term (as written) to a rendering.
    A proposal for a term the glossary also renders is replaced (and counted); one whose
    normalized form is in ``forbidden`` (normalized forbidden variants) is dropped.
    """
    norm = normalize
    terms: list[DefinedTerm] = []
    overridden = dropped = 0
    for source_term in found:
        approved = glossary.get(source_term)
        proposed = (proposals.get(source_term) or "").strip()
        if approved is not None:
            if proposed and norm(proposed) != norm(approved):
                overridden += 1
            terms.append(
                DefinedTerm(source_term=source_term, target_term=approved, origin="glossary")
            )
        elif proposed:
            if norm(proposed) in forbidden:
                dropped += 1
                continue
            terms.append(
                DefinedTerm(source_term=source_term, target_term=proposed, origin="proposed")
            )
    warnings = []
    if overridden:
        warnings.append(GLOSSARY_OVERRIDE_WARNING.format(count=overridden))
    if dropped:
        warnings.append(FORBIDDEN_PROPOSAL_WARNING.format(count=dropped))
    return terms, warnings


def _excerpts(text: str, terms: Sequence[str]) -> str:
    """The text that defines each term: from its first quoted mention, a few hundred chars."""
    flat = " ".join(text.split())
    seen: list[tuple[int, str]] = []
    for term in terms:
        start = flat.find(term)
        if start < 0:
            continue
        if start > 0 and flat[start - 1] in '"“「':
            start -= 1  # from the opening quote mark
        seen.append((start, flat[start : start + DEFINITION_EXCERPT_CHARS]))
    parts: list[str] = []
    end = -1
    for start, excerpt in sorted(seen):
        if start < end:  # inside the previous excerpt already
            continue
        parts.append(excerpt)
        end = start + len(excerpt)
    return "\n".join(parts)


def _glossary_key(terms: Sequence[GlossaryTerm]) -> str:
    rows = sorted((t.source_term, t.target_term, tuple(t.forbidden_variants)) for t in terms)
    return hashlib.sha256(repr(rows).encode("utf-8")).hexdigest()


class DefinedTermsResolver:
    """Finds a document's defined terms and gives each one rendering, once per document."""

    def __init__(self, prompts_dir: Traversable, version: str = "v1") -> None:
        self._template = PromptTemplate(prompts_dir / f"propose_terms.{version}.md")
        self._cache: OnceCache[DefinedTerms] = OnceCache()

    @property
    def template_id(self) -> str:
        return self._template.template_id

    def resolve(
        self,
        chat: ChatModel | None,
        text: str,
        source: LanguageProfile,
        target: LanguageProfile,
        glossary: Sequence[GlossaryTerm],
    ) -> DefinedTerms:
        """Defined terms of ``text`` (the whole document's source) in this direction.

        ``glossary`` is the direction's glossary (`GlossaryRepository.terms_for`); empty
        with no domain, so every rendering is then proposed. ``chat`` None proposes
        nothing: only glossary renderings are kept.
        """
        key = (
            document_key(text),
            source.code,
            target.code,
            chat.name if chat else None,
            self.template_id,
            _glossary_key(glossary),
        )
        result, cached = self._cache.get(
            key,
            lambda: self._resolve(chat, text, source, target, glossary),
            keep=lambda r: r.reusable,
        )
        if not cached:
            return result
        return result.model_copy(update={"usage": Usage(), "cached": True, "elapsed_ms": 0.0})

    def _resolve(
        self,
        chat: ChatModel | None,
        text: str,
        source: LanguageProfile,
        target: LanguageProfile,
        glossary: Sequence[GlossaryTerm],
    ) -> DefinedTerms:
        started = time.perf_counter()
        found = source.find_definitions(text)
        by_source = {source.normalize(t.source_term): t for t in glossary}
        approved = {
            term: by_source[source.normalize(term)].target_term
            for term in found
            if source.normalize(term) in by_source
        }
        forbidden = frozenset(
            target.normalize(v) for t in glossary for v in t.forbidden_variants if v.strip()
        )
        to_propose = [term for term in found if term not in approved]
        proposals: dict[str, str] = {}
        usage = Usage()
        model: str | None = None
        warnings: list[str] = []
        calls = 0
        if chat is not None and to_propose:
            calls = 1
            names = {"source_name": source.name, "target_name": target.name}
            system = self._template.render("system", **names)
            user = self._template.render(
                "user",
                definitions=_excerpts(text, to_propose),
                terms="\n".join(f"[{n}] {term}" for n, term in enumerate(to_propose, 1)),
            ).strip()
            try:
                completion = chat.complete(system, user)
            except Exception as exc:  # provider SDKs raise many types
                if is_rate_limit(exc):
                    raise
                warnings.append(PROPOSAL_FAILED_WARNING.format(reason=type(exc).__name__))
            else:
                usage, model = completion.usage, completion.model
                answers = parse_numbered_output(completion.text, len(to_propose))
                if answers is None:
                    warnings.append(PROPOSAL_FAILED_WARNING.format(reason="numbering"))
                else:
                    proposals = {
                        term: answer.strip().strip("\"“”「」'")
                        for term, answer in zip(to_propose, answers, strict=True)
                    }
        terms, merge_warnings = merge_renderings(
            found, approved, proposals, forbidden=forbidden, normalize=target.normalize
        )
        return DefinedTerms(
            terms=terms,
            found=found,
            usage=usage,
            call_usage=usage,
            model=model,
            template_id=self.template_id,
            proposal_failed=bool(warnings),
            calls=calls,
            elapsed_ms=round((time.perf_counter() - started) * 1000, 3),
            warnings=[*warnings, *merge_warnings],
        )
