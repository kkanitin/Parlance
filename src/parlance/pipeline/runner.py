"""Composes the stages: segment → glossary lookup → memory retrieval → prompt →
model call → post-check → result with metadata.

With the `refine` feature (PAR-166) a second pass follows the draft: an MQM critic
annotates the draft's segments (all, or those the needs-review flag marks), the translator
fixes the flagged spans, and every check is re-run on the final text.

With the `naturalize` feature (PAR-220) the draft (refined, if `refine` is on too) is
rewritten to read natively for its genre, without the source in the prompt; each segment's
rewrite is kept only if the L1 gates and L2 term adherence still pass on it and, with a
meaning checker (PAR-237), a model that sees the source finds no change in meaning the draft
did not have; every check is re-run on the final text.

With the `locale_formatting` feature (PAR-236) each answer (draft, refined segment, rewrite)
is put in the genre's digits and list punctuation by rule before anything checks it.

With `genre_conventions` or `genre_rewrite` (PAR-235) the translate or the naturalize prompt
shows the genre's own set phrases and native excerpts.

The runner only branches on *mode features*, never on language.
"""

import threading
import time
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import Any

from parlance.document_context.defined_terms import DefinedTerms, DefinedTermsResolver
from parlance.document_context.summary import DocumentSummarizer, DocumentSummary
from parlance.errors import ModelCallError, RequestError
from parlance.fact_check import check_facts
from parlance.glossary.repository import DomainSource, GlossaryRepository
from parlance.glossary.term_checker import check_terms
from parlance.models import (
    FactIssue,
    FactReport,
    GlossaryTerm,
    LangPair,
    MqmError,
    MqmSeverity,
    NaturalizeReport,
    NaturalizeSegment,
    RefineReport,
    RefineScope,
    ReviewSummary,
    Segment,
    SegmentSignals,
    TermReport,
    TranslationMemoryMatch,
    TranslationRequest,
    TranslationResult,
    Usage,
)
from parlance.naturalize.guard import (
    DOCUMENT_WORSE,
    GUARD_ERROR,
    GuardVerdict,
    check_rewrite,
    worse_gates,
)
from parlance.naturalize.meaning import (
    MEANING_CHECK_ERROR,
    MEANING_CHECK_FAILED_WARNING,
    MeaningCheck,
    MeaningChecker,
    MeaningItem,
    MeaningVerdict,
    with_neighbours,
)
from parlance.naturalize.rewriter import NATURALIZE_FAILED_WARNING, Rewrite, Rewriter
from parlance.output_check import check_output
from parlance.pipeline import stages
from parlance.pipeline.genre_conventions import GenreConventions, conventions_for, readable
from parlance.pipeline.locale_formatting import LocaleFormatter, formatter_for
from parlance.pipeline.modes import ModeFeatures, Variant, resolve
from parlance.pipeline.segment_signals import build_segment_signals
from parlance.profiles import LanguageProfile, get_profile, resolve_register
from parlance.profiles.translationese import pack_for
from parlance.prompt_template import (
    BuiltPrompt,
    DocumentWindow,
    GenreText,
    PromptBuilder,
    parse_numbered_output,
)
from parlance.quality.confidence import DEFAULT_REVIEW_THRESHOLD, assess
from parlance.quality.estimator import QualityEstimator
from parlance.refine.critic import Critique, MqmCritic
from parlance.refine.refiner import Refinement, Refiner, flagged
from parlance.sources import segmentation
from parlance.sources.base import Document, Source
from parlance.sources.plain_text import PlainTextSource
from parlance.stage_timing import clocked, timed
from parlance.tracing import NoopTracer, Span, SpanKind, Tracer
from parlance.translation_memory.repository import TranslationMemoryRepository
from parlance.translators.base import (
    ChatModel,
    SegmentTranslator,
    UnsupportedDirectionError,
    is_rate_limit,
)
from parlance.translators.local import endpoint_host

# Warning on a result whose model broke the `[n]` numbering; the eval summary counts it.
NUMBERING_WARNING = "segment numbering not preserved"
# Warning when the quality estimate call fails (the translation is still returned).
QUALITY_ESTIMATE_FAILED_WARNING = "quality estimate failed ({error})"
# Refine pass (PAR-166). Document-level only: the draft stands with its own checks, so
# none of these flags a segment for review.
REFINE_SKIPPED_WARNING = "refine skipped: the draft lost its segment numbering"
NATURALIZE_SKIPPED_WARNING = "naturalize skipped: the draft lost its segment numbering"
CRITIQUE_CALL_FAILED_WARNING = "critique failed ({error}); kept the draft"
# A named genre (PAR-234) that is not used, or that the target language has no entry for.
GENRE_UNUSED_WARNING = (
    "genre changes nothing without the language_pack, genre_conventions, genre_rewrite or "
    "locale_formatting feature"
)
GENRE_UNKNOWN_WARNING = (
    "no {genre!r} genre entry for {language}: no native excerpt, set phrase or formatting is used"
)
# The genre flags (PAR-235) with no genre to follow: the prompts are as without them.
CONVENTIONS_NO_GENRE_WARNING = "genre_conventions and genre_rewrite change nothing without a genre"
# `locale_formatting` (PAR-236) with nothing to format by: the text is as the model wrote it.
FORMATTING_NO_GENRE_WARNING = "locale_formatting changes nothing without a genre"
FORMATTING_NONE_WARNING = (
    "the {genre!r} genre entry for {language} has no formatting: locale_formatting changes nothing"
)
REFINE_SAME_MODEL_WARNING = (
    "the critic is the translation model ({model}); it reviews its own draft"
)


def genre_warning(
    genre: str | None,
    target: LanguageProfile,
    *,
    language_pack: bool,
    locale_formatting: bool,
    conventions: bool = False,
) -> str | None:
    """Why the prompts or the formatting do not follow the named ``genre``, or why
    `locale_formatting` or a genre flag (``conventions``) has none to follow; None when there
    is nothing to say."""
    if genre is None:
        if conventions:
            return CONVENTIONS_NO_GENRE_WARNING
        return FORMATTING_NO_GENRE_WARNING if locale_formatting else None
    if not language_pack and not locale_formatting and not conventions:
        return GENRE_UNUSED_WARNING
    pack = pack_for(target)
    if pack is None or genre not in pack.genres:
        return GENRE_UNKNOWN_WARNING.format(genre=genre, language=target.code)
    if locale_formatting and formatter_for(target, genre) is None:
        return FORMATTING_NONE_WARNING.format(genre=genre, language=target.code)
    return None


def _described_genre(prepared: "PreparedTranslation") -> str | None:
    """What the naturalize prompts say the text is: the document's brief, else the named
    genre (with `language_pack` or a genre's conventions in the prompt, whose excerpts are "in
    this genre"), else the domain."""
    request = prepared.request
    shown = resolve(request).features.language_pack or prepared.rewrite_genre is not None
    named = readable(request.genre) if shown and request.genre else None
    return request.document_summary or named or request.domain


class PipelineConfigError(RuntimeError):
    """A mode was requested whose back-end is not configured."""


class UnknownModelError(RequestError):
    """A request named a model this pipeline was not built with."""


class EmptyInputError(RequestError):
    """The request has no text to translate."""


@dataclass
class PreparedTranslation:
    """Everything decided before the model call (also what --dry-run shows)."""

    request: TranslationRequest
    pair: LangPair
    source: LanguageProfile
    target: LanguageProfile
    segments: list[Segment]
    terms: list[GlossaryTerm]  # found in the source; used for the post-check in every mode
    # The direction's whole glossary: the post-check blanks longer target terms that
    # contain an expected one (被保険者 is not a hit for 保険者).
    glossary: list[GlossaryTerm]
    memory: list[TranslationMemoryMatch]  # examples put in the prompt (empty unless `memory`)
    prompt: BuiltPrompt | None  # None for machine-translation modes
    document: Document | None = None  # the loaded source (block metadata for segment signals)
    terms_by_segment: list[list[GlossaryTerm]] | None = None  # `terms`, per segment
    # Each segment's own memory matches; None when the memory feature is off.
    memory_by_segment: list[list[TranslationMemoryMatch]] | None = None
    # With `defined_terms` (PAR-173): the request's defined terms found in this source, as
    # glossary terms (term_id = the source term) for the post-check; None when off.
    defined_terms: list[GlossaryTerm] | None = None
    # With `locale_formatting` (PAR-236): applied to every answer; None = nothing to format by.
    formatter: LocaleFormatter | None = None
    # With `genre_conventions` or `genre_rewrite` (PAR-235): what the prompts show of the
    # genre's own conventions; None = nothing to show.
    conventions: GenreConventions | None = None

    @property
    def rewrite_genre(self) -> GenreText | None:
        """The genre's conventions for the naturalize prompt; None when it shows none."""
        if self.conventions is None or not self.conventions.report.in_rewrite_prompt:
            return None
        return self.conventions.text


@dataclass
class DocumentContext:
    """A document's summary and defined terms, computed once for all its blocks (PAR-174).

    ``summary`` and ``defined_terms`` are None when their feature is off. ``usage`` is
    what the calls cost (empty on a cache hit); ``warnings`` are document-level.
    """

    summary: DocumentSummary | None = None
    defined_terms: DefinedTerms | None = None
    usage: Usage = field(default_factory=Usage)
    # What the calls cost when they were made, also on a cache hit (an eval's per-variant cost).
    call_usage: Usage = field(default_factory=Usage)
    warnings: list[str] = field(default_factory=list)

    def request_fields(self) -> dict[str, object]:
        """The `TranslationRequest` fields this context fills."""
        fields: dict[str, object] = {}
        if self.summary is not None:
            fields["document_summary"] = self.summary.text
        if self.defined_terms is not None:
            fields["defined_terms"] = self.defined_terms.terms
        return fields


@dataclass(frozen=True)
class ModelCallOutput:
    """What one model call returned, from the LLM or the machine translator."""

    text: str  # the translation, reassembled from the segments
    model: str
    usage: Usage
    parts: list[str] | None  # per-segment translations; None if the numbering broke
    raw: str | None = None  # the LLM's answer before reassembly; None for machine translation
    warnings: list[str] = field(default_factory=list)


@dataclass
class _Checked:
    """The post-check of one translation: terms, facts, warnings and per-segment signals."""

    report: TermReport
    facts: FactReport
    warnings: list[str]
    signals: list[SegmentSignals]


@dataclass
class _QualityTotals:
    """The quality estimate's calls in one translation, added up."""

    usage: Usage | None = None
    label: str | None = None

    def add(self, usage: Usage, label: str) -> None:
        self.usage = usage if self.usage is None else self.usage + usage
        self.label = label


@dataclass
class _RefinePass:
    """What the critic and refine calls changed, per segment."""

    report: RefineReport
    parts: list[str] | None = None  # the final per-segment translations; None = unchanged
    raw: str | None = None  # the refiner's answer before parsing; None = no refine call
    refined: list[bool] = field(default_factory=list)
    critique: list[list[MqmError] | None] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    latency_ms: int = 0


@dataclass
class _NaturalizePass:
    """What the naturalize rewrite and its guard changed (PAR-220)."""

    report: NaturalizeReport
    parts: list[str] | None = None  # the final per-segment translations; None = unchanged
    raw: str | None = None  # the rewriter's answer before parsing; None = no call
    changed: list[bool] = field(default_factory=list)  # per segment: rewrite accepted
    warnings: list[str] = field(default_factory=list)
    latency_ms: int = 0


class TranslationPipeline:
    """Translate requests with the configured repositories and back-ends."""

    def __init__(
        self,
        *,
        glossary: GlossaryRepository,
        memory: TranslationMemoryRepository,
        prompt_builder: PromptBuilder,
        chat_model: ChatModel | None = None,
        chat_models: Mapping[str, ChatModel] | None = None,
        machine_translators: Mapping[str, SegmentTranslator] | None = None,
        tracer: Tracer | None = None,
        memory_limit: int = 3,
        quality_estimator: QualityEstimator | None = None,
        review_threshold: float = DEFAULT_REVIEW_THRESHOLD,
        critic: MqmCritic | None = None,
        refiner: Refiner | None = None,
        refine_scope: RefineScope = "all",
        refine_min_severity: MqmSeverity = "minor",
        rewriter: Rewriter | None = None,
        naturalize_raises_rate_limits: bool = False,
        meaning_checker: MeaningChecker | None = None,
        meaning_chat_model: ChatModel | None = None,
    ) -> None:
        self._glossary = glossary
        self._memory = memory
        self._prompts = prompt_builder
        self._chat = chat_model
        # Models a request may name besides the default (keyed by LiteLLM model string).
        # Never built on demand: a request cannot make the server call an arbitrary model.
        self._chat_models = dict(chat_models or {})
        # Keyed by `ModeFeatures.machine` (google, deepl); built only when a caller asks.
        self._machines = dict(machine_translators or {})
        self._tracer = tracer or NoopTracer()
        self._memory_limit = memory_limit
        # Reference-free quality estimate (PAR-65); None = off: no extra call, no cost.
        self._quality = quality_estimator
        self._review_threshold = review_threshold  # default for requests that name none
        # Refine pass (PAR-166): used only by requests with the `refine` feature.
        self._critic = critic
        self._refiner = refiner
        self._refine_scope = refine_scope  # default for requests that name none
        self._refine_min_severity = refine_min_severity
        # Naturalize pass (PAR-220): used only by requests with the `naturalize` feature.
        self._rewriter = rewriter
        # A rate-limited rewrite keeps the draft (it already passed its checks) unless the
        # caller retries items (the eval): then it is raised so the measure stays honest.
        self._naturalize_raises_rate_limits = naturalize_raises_rate_limits
        # Meaning check on the rewrites the guard accepted (PAR-237); None = not checked.
        # Its model: ``meaning_chat_model``, else the request's own chat model.
        self._meaning_checker = meaning_checker
        self._meaning_chat = meaning_chat_model
        # Document context (PAR-174): built on first use, shared by every caller of this
        # pipeline, so their caches make one call per document.
        # Made on first use, under a lock: concurrent eval items must share one cache, or
        # each would make its own document summary call.
        self._summarizer: DocumentSummarizer | None = None
        self._defined_terms: DefinedTermsResolver | None = None
        self._document_lock = threading.Lock()

    @property
    def models(self) -> list[str]:
        """Model names a request may ask for (the default first)."""
        default = [self._chat.name] if self._chat is not None else []
        return default + [m for m in self._chat_models if m not in default]

    def chat_model_for(self, model: str | None) -> ChatModel:
        """The chat model for a request's ``model`` (None = the default).

        Raises UnknownModelError for a model this pipeline was not built with,
        and PipelineConfigError when no LLM is configured at all.
        """
        if model is None or (self._chat is not None and model == self._chat.name):
            if self._chat is None:
                raise PipelineConfigError("No LLM configured")
            return self._chat
        if model in self._chat_models:
            return self._chat_models[model]
        raise UnknownModelError(f"model {model!r} is not configured; available: {self.models}")

    @property
    def tracer(self) -> Tracer:
        """Where pipeline spans go (the eval runner adds run and item ids through it)."""
        return self._tracer

    def flush_traces(self) -> None:
        """Send buffered trace spans (call at the end of a CLI command or eval run)."""
        self._tracer.flush()

    @contextmanager
    def _span(self, name: str, *, kind: SpanKind = "span", **attrs: Any) -> Iterator[Span]:
        """A stage's trace span, timed into the translation's stage clock (PAR-229).

        A `generation` span is one model call. The time is measured whatever the tracer.
        """
        with (
            timed(name, model_call=kind == "generation"),
            self._tracer.span(name, kind=kind, **attrs) as span,
        ):
            yield span

    @property
    def machine_translators_info(self) -> dict[str, dict[str, str | None]]:
        """Each machine translator's model and endpoint host (no path or key), for manifests."""
        return {
            name: {
                "model": machine.name,
                "endpoint": endpoint_host(getattr(machine, "endpoint", None)),
            }
            for name, machine in sorted(self._machines.items())
        }

    @property
    def quality_estimator_info(self) -> dict[str, str | None] | None:
        """What scores segments (name and prompt), for manifests; None when it is off."""
        if self._quality is None:
            return None
        return {
            "estimator": self._quality.name,
            "template": getattr(self._quality, "template_id", None),
        }

    @property
    def refine_info(self) -> dict[str, str] | None:
        """The critic, both templates and the defaults, for manifests; None without a critic."""
        if self._critic is None or self._refiner is None:
            return None
        return {
            "critic": self._critic.name,
            "critic_model": self._critic.model,
            "critique_template": self._critic.template_id,
            "refine_template": self._refiner.template_id,
            "scope": self._refine_scope,
            "min_severity": self._refine_min_severity,
        }

    @property
    def naturalize_info(self) -> dict[str, str] | None:
        """The rewrite template and the meaning check's template and model (the request's
        own when none is set), for manifests; None without a rewriter."""
        if self._rewriter is None:
            return None
        info = {"template": self._rewriter.template_id}
        if self._meaning_checker is not None:
            info["meaning_check"] = self._meaning_checker.template_id
            info["meaning_check_model"] = (
                self._meaning_chat.name if self._meaning_chat is not None else "translator"
            )
        return info

    def genre_rewrite_template_id_for(self, requests: Iterable[TranslationRequest]) -> str | None:
        """The naturalize prompt `genre_rewrite` uses, for manifests; None without a rewriter
        or when none of ``requests`` is shown a genre's conventions in it."""
        if self._rewriter is None:
            return None
        shown = (_conventions(r, resolve(r).features) for r in requests)
        if not any(c is not None and c.report.in_rewrite_prompt for c in shown):
            return None
        return self._rewriter.genre_template_id

    def domains(self) -> list[str]:
        """Domains with a glossary or translation memory entry, sorted (for a domain picker).

        A repository that cannot list its domains contributes none.
        """
        found: set[str] = set()
        for repository in (self._glossary, self._memory):
            if isinstance(repository, DomainSource):
                found.update(repository.domains())
        return sorted(found)

    @property
    def prompt_template_id(self) -> str:
        """Id of the prompt template used by LLM modes without document context."""
        return self._prompts.template.template_id

    def prompt_template_id_for(
        self, features: ModeFeatures, requests: Iterable[TranslationRequest] = ()
    ) -> str:
        """Id of the template ``features`` use: `translate.v2` with any document feature,
        and the genre section's id after it when `genre_conventions` shows that section to
        one of ``requests`` (the flag alone is not enough: a request with no genre, or whose
        target language has no entry for it, is built without the section)."""
        return self._prompts.template_id(
            document_template=features.document_template,
            genre=features.genre_conventions
            and any(_conventions(r, features) is not None for r in requests),
        )

    @property
    def summarizer(self) -> DocumentSummarizer:
        with self._document_lock:
            if self._summarizer is None:
                self._summarizer = DocumentSummarizer(self._prompts.prompts_dir)
            return self._summarizer

    @property
    def defined_terms_resolver(self) -> DefinedTermsResolver:
        with self._document_lock:
            if self._defined_terms is None:
                self._defined_terms = DefinedTermsResolver(self._prompts.prompts_dir)
            return self._defined_terms

    def document_context(self, request: TranslationRequest, text: str) -> DocumentContext:
        """The summary and defined terms of a document whose whole source is ``text``.

        Only what ``request``'s features use is computed, with the request's own model
        (each `@model` variant pays for its own). A failed call only adds a warning; a
        rate limit is raised as `ModelCallError`, so a caller can retry. Cached per
        document, so repeated calls (eval items, retries) cost nothing.
        """
        features = resolve(request).features
        context = DocumentContext()
        if features.engine != "llm" or not (features.summary or features.defined_terms):
            return context
        chat = self.chat_model_for(resolve(request).model)
        source = get_profile(request.source_lang)
        target = get_profile(request.target_lang)
        try:
            if features.summary:
                context.summary = self.summarizer.summarize(chat, text, source, target)
                context.usage = context.usage + context.summary.usage
                context.call_usage = context.call_usage + context.summary.call_usage
                context.warnings.extend(context.summary.warnings)
            if features.defined_terms:
                pair = LangPair(
                    source_lang=source.code,
                    target_lang=target.code,
                    source_locale=request.source_locale or source.default_locale,
                    target_locale=request.target_locale or target.default_locale,
                )
                glossary = self._glossary.terms_for(pair, request.domain)
                context.defined_terms = self.defined_terms_resolver.resolve(
                    chat, text, source, target, glossary
                )
                context.usage = context.usage + context.defined_terms.usage
                context.call_usage = context.call_usage + context.defined_terms.call_usage
                context.warnings.extend(context.defined_terms.warnings)
        except Exception as exc:  # only rate limits get here (the modules catch the rest)
            raise ModelCallError(f"{type(exc).__name__}: {exc}") from exc
        return context

    def prepare(
        self, request: TranslationRequest, source: Source | None = None
    ) -> PreparedTranslation:
        """Run every stage up to (not including) the model call."""
        features = resolve(request).features
        source_profile = get_profile(request.source_lang)
        target_profile = get_profile(request.target_lang)
        register = resolve_register(target_profile, request.register_id)  # validate early
        pair = LangPair(
            source_lang=source_profile.code,
            target_lang=target_profile.code,
            source_locale=request.source_locale or source_profile.default_locale,
            target_locale=request.target_locale or target_profile.default_locale,
        )

        with self._span("segment"):
            document: Document = (source or PlainTextSource(request.text)).load()
            segments = segmentation.segment(document, source_profile)

        with self._span("glossary_lookup"):
            glossary = self._glossary.terms_for(pair, request.domain)
            terms_by_segment = stages.lookup_terms_by_segment(segments, glossary, source_profile)
            terms = stages.merge_terms(terms_by_segment)

        memory: list[TranslationMemoryMatch] = []
        memory_by_segment: list[list[TranslationMemoryMatch]] | None = None
        if features.memory and self._memory_limit > 0:
            with self._span("translation_memory_retrieval"):
                retrieval = stages.retrieve_memory_detailed(
                    segments,
                    self._memory,
                    pair,
                    request.domain,
                    self._memory_limit,
                    exclude=request.memory_exclude,
                )
                memory, memory_by_segment = retrieval.examples, retrieval.per_segment

        conventions = _conventions(request, features)

        prompt = None
        if features.engine == "llm":
            with self._span("build_prompt"):
                prompt = self._prompts.build(
                    segments,
                    source_profile,
                    target_profile,
                    pair.source_locale,
                    pair.target_locale,
                    domain=request.domain if features.domain else None,
                    glossary=terms if features.glossary else None,
                    register=register if features.register else None,
                    register_domain=request.domain,  # even without the domain feature
                    context_before=request.context_before if features.context else None,
                    memory=memory or None,
                    document_template=features.document_template,
                    summary=request.document_summary if features.summary else None,
                    defined_terms=request.defined_terms if features.defined_terms else None,
                    window=_window(request) if features.window else None,
                    genre=conventions.text
                    if conventions is not None and features.genre_conventions
                    else None,
                )

        defined_terms = None
        if features.defined_terms:
            as_terms = _defined_glossary_terms(request, pair)
            defined_terms = stages.merge_terms(
                stages.lookup_terms_by_segment(segments, as_terms, source_profile)
            )

        return PreparedTranslation(
            request=request,
            pair=pair,
            source=source_profile,
            target=target_profile,
            segments=segments,
            terms=terms,
            glossary=glossary,
            memory=memory,
            prompt=prompt,
            document=document,
            terms_by_segment=terms_by_segment,
            memory_by_segment=memory_by_segment,
            defined_terms=defined_terms,
            formatter=formatter_for(target_profile, request.genre)
            if features.locale_formatting
            else None,
            conventions=conventions,
        )

    def translate(
        self, request: TranslationRequest, source: Source | None = None
    ) -> TranslationResult:
        """Full run, including the model call and terminology post-check.

        One trace per call: every stage is a child of the ``translate`` span.
        """
        variant = resolve(request)
        with self._tracer.span(
            "translate",
            mode=variant.label,
            features=variant.features.enabled,
            direction=f"{request.source_lang}->{request.target_lang}",
            source_lang=request.source_lang,
            target_lang=request.target_lang,
            domain=request.domain,
        ) as span:
            with clocked() as clock:
                result = self._translate(request, variant, source)
                result.timings = clock.timings()
            span.record_content(input=request.text, output=result.text)
            span.update(
                model=result.model,
                lang_pair=result.lang_pair,
                segments=result.segments,
                terms_hit=len(result.terms.hit),
                terms_missed=len(result.terms.missed),
                forbidden_used=len(result.terms.forbidden_used),
                memory_matches=len(result.memory),
                warnings=len(result.warnings),
                prompt_version=result.prompt_version,
                input_tokens=result.usage.input_tokens,
                output_tokens=result.usage.output_tokens,
                cost_usd=result.usage.cost_usd,
            )
        return result

    def _translate(
        self, request: TranslationRequest, variant: Variant, source: Source | None
    ) -> TranslationResult:
        prepared = self.prepare(request, source)
        if not prepared.segments:
            raise EmptyInputError("Nothing to translate: input is empty")

        # Chosen before the call so an unknown model is a request error, not a model failure.
        chat = None if prepared.prompt is None else self.chat_model_for(variant.model)
        refining, naturalizing = self._passes(variant, chat, prepared)
        started = time.perf_counter()
        with self._span(
            "model_call",
            kind="generation",
            mode=variant.label,
            prompt_version=prepared.prompt.template_id if prepared.prompt else None,
            segments=len(prepared.segments),
        ) as span:
            try:
                if prepared.prompt is None or chat is None:
                    output = self._call_machine(prepared, variant.features.machine)
                else:
                    output = self._call_llm(prepared, prepared.prompt, chat)
            except (PipelineConfigError, UnsupportedDirectionError):
                raise
            except Exception as exc:  # provider SDKs raise many types; normalize them
                raise ModelCallError(f"{type(exc).__name__}: {exc}") from exc
            latency_ms = round((time.perf_counter() - started) * 1000)
            span.record_content(
                input={"system": prepared.prompt.system, "user": prepared.prompt.user}
                if prepared.prompt
                else [s.text for s in prepared.segments],
                output=output.raw if output.raw is not None else output.text,
            )
            span.record_usage(output.model, output.usage)
            span.update(latency_ms=latency_ms, pricing=output.usage.pricing)

        output = _formatted(prepared, output)
        with self._span("post_check"):
            checked = self._check(prepared, output.text, output.parts, output.raw, output.warnings)

        usage = output.usage
        # Genre, quality estimate and refine warnings, after the checks' own.
        extra = _genre_warnings(prepared, variant.features)
        quality = _QualityTotals()
        threshold = (
            self._review_threshold if request.review_threshold is None else request.review_threshold
        )
        scope = request.refine_scope or self._refine_scope
        # `needs_review` picks the segments to refine from the draft's own flags.
        gate = refining and scope == "needs_review"
        if not refining or gate:
            if self._quality is not None:
                self._add_quality(prepared, checked.signals, extra, quality)
            self._decide(checked, extra, threshold)

        refine: _RefinePass | None = None
        if refining and chat is not None:
            checked, refine = self._second_pass(
                prepared,
                request,
                chat,
                output,
                checked,
                scope=scope,
                extra=extra,
                quality=quality,
                threshold=threshold,
            )
            latency_ms += refine.latency_ms  # model time only, as for the draft (not the judge)
            usage = usage + refine.report.critique_usage + refine.report.refine_usage
        text = (
            output.text
            if refine is None or refine.parts is None
            else stages.assemble(prepared.segments, refine.parts, prepared.target)
        )

        naturalize: _NaturalizePass | None = None
        if naturalizing and chat is not None:
            checked, text, naturalize = self._naturalize_pass(
                prepared,
                request,
                chat,
                output=output,
                refine=refine,
                checked=checked,
                text=text,
                extra=extra,
                quality=quality,
                threshold=threshold,
            )
            latency_ms += naturalize.latency_ms
            usage = usage + naturalize.report.usage + naturalize.report.meaning_usage

        if quality.usage is not None:
            usage = usage + quality.usage
        review = ReviewSummary(
            flagged=sum(bool(s.needs_review) for s in checked.signals),
            total=len(checked.signals),
            threshold=threshold,
        )

        return TranslationResult(
            text=text,
            mode=variant.label,
            features=variant.features.enabled,
            lang_pair=str(prepared.pair),
            domain=request.domain,
            register_id=request.register_id or prepared.target.default_register,
            model=output.model,
            prompt_version=prepared.prompt.template_id if prepared.prompt else None,
            latency_ms=latency_ms,
            usage=usage,
            segments=len(prepared.segments),
            terms=checked.report,
            facts=checked.facts,
            matched_terms=prepared.terms,
            memory=prepared.memory,
            warnings=checked.warnings + extra,
            segment_signals=checked.signals,
            quality_usage=quality.usage,
            quality_estimator=quality.label,
            review=review,
            refine=None if refine is None else refine.report,
            naturalize=None if naturalize is None else naturalize.report,
            locale_formatting=None if prepared.formatter is None else prepared.formatter.report,
            genre_conventions=None if prepared.conventions is None else prepared.conventions.report,
            defined_terms=self._check_defined_terms(prepared, text),
        )

    @staticmethod
    def _check_defined_terms(prepared: PreparedTranslation, text: str) -> TermReport | None:
        """The defined terms of this source checked in the final output; None when off.

        Longer glossary and defined target terms that contain a rendering are blanked first,
        as for glossary terms (`check_terms`).
        """
        if prepared.defined_terms is None:
            return None
        every = _defined_glossary_terms(prepared.request, prepared.pair)
        return check_terms(
            prepared.defined_terms, text, prepared.target, glossary=[*prepared.glossary, *every]
        )

    def _second_pass(
        self,
        prepared: PreparedTranslation,
        request: TranslationRequest,
        chat: ChatModel,
        output: ModelCallOutput,
        checked: _Checked,
        *,
        scope: RefineScope,
        extra: list[str],
        quality: _QualityTotals,
        threshold: float,
    ) -> tuple[_Checked, _RefinePass]:
        """Critique and refine the draft, then check and decide again on the final text.

        With the `needs_review` scope ``checked`` already carries the draft's decisions,
        which pick the segments to send.
        """
        gate = scope == "needs_review"
        selected = [
            index for index, signal in enumerate(checked.signals) if not gate or signal.needs_review
        ]
        refine = self._refine(
            prepared, request, chat, output, checked, selected=selected, scope=scope
        )
        extra.extend(refine.warnings)
        if gate:  # `selected` is exactly the draft segments that needed review
            refine.report.draft_flagged = len(selected)
        if refine.parts is not None:
            checked = self._recheck(
                prepared, output, refine, draft=checked, gate=gate, extra=extra, quality=quality
            )
        elif self._quality is not None and not gate:
            self._add_quality(prepared, checked.signals, extra, quality)
        for index, signal in enumerate(checked.signals):
            signal.critique = refine.critique[index]
            if refine.refined[index] and output.parts is not None:
                signal.draft = output.parts[index]
        self._decide(checked, extra, threshold)
        return checked, refine

    def _check(
        self,
        prepared: PreparedTranslation,
        text: str,
        parts: list[str] | None,
        raw: str | None,
        warnings: list[str],
    ) -> _Checked:
        """Terms, facts, output warnings and segment signals of one translation."""
        report = check_terms(prepared.terms, text, prepared.target, glossary=prepared.glossary)
        source_text = " ".join(s.text for s in prepared.segments)
        facts = check_facts(source_text, text, prepared.source, prepared.target)
        all_warnings = warnings + check_output(
            source_text, text, prepared.source, prepared.target, raw_output=raw
        )
        signals = build_segment_signals(
            prepared.segments,
            translations=parts,
            terms_by_segment=(
                prepared.terms_by_segment
                if prepared.terms_by_segment is not None
                else [[] for _ in prepared.segments]
            ),
            memory_by_segment=prepared.memory_by_segment,
            source=prepared.source,
            target=prepared.target,
            glossary=prepared.glossary,
            document=prepared.document,
            alignment_warning=NUMBERING_WARNING,
        )
        return _Checked(report, facts, all_warnings, signals)

    @staticmethod
    def _decide(checked: _Checked, extra: list[str], threshold: float) -> None:
        """Set each segment's confidence and needs-review flag (`quality.confidence.assess`)."""
        document_warnings = checked.warnings + extra
        for signal in checked.signals:
            decision = assess(
                signal, document_warnings, threshold, checked.report.missed, checked.facts
            )
            signal.confidence = decision.confidence
            signal.needs_review = decision.needs_review
            signal.reasons = decision.reasons

    def _add_quality(
        self,
        prepared: PreparedTranslation,
        signals: list[SegmentSignals],
        warnings: list[str],
        totals: _QualityTotals,
    ) -> None:
        usage, label = self._estimate_quality(prepared, signals, warnings)
        totals.add(usage, label)

    def _recheck(
        self,
        prepared: PreparedTranslation,
        output: ModelCallOutput,
        refine: _RefinePass,
        *,
        draft: _Checked,
        gate: bool,
        extra: list[str],
        quality: _QualityTotals,
    ) -> _Checked:
        """Every check again on the refined text, so the flags describe the output.

        With the `needs_review` scope the draft was already scored: unrefined segments keep
        that score and only the refined ones are re-scored.

        Markdown is looked for in both answers as the models wrote them (the draft's and
        the refiner's), since parsing joins the lines a heading or bullet needs. A segment
        whose markdown the refiner removed therefore stays flagged: it errs on the side of
        review.
        """
        assert refine.parts is not None  # noqa: S101 - narrows the type for mypy
        text = stages.assemble(prepared.segments, refine.parts, prepared.target)
        raw = "\n".join(answer for answer in (output.raw, refine.raw) if answer is not None)
        with self._span("post_check"):
            checked = self._check(prepared, text, refine.parts, raw, output.warnings)
        if self._quality is None:
            return checked
        rescore = checked.signals
        if gate:
            for old, new, refined in zip(
                draft.signals, checked.signals, refine.refined, strict=True
            ):
                if not refined:
                    new.quality_score, new.quality_reason = old.quality_score, old.quality_reason
            rescore = [s for s, done in zip(checked.signals, refine.refined, strict=True) if done]
        self._add_quality(prepared, rescore, extra, quality)
        return checked

    def _passes(
        self, variant: Variant, chat: ChatModel | None, prepared: PreparedTranslation
    ) -> tuple[bool, bool]:
        """Whether this request refines and naturalizes; refused before the draft call
        when the pipeline lacks what a requested pass needs."""
        refining = variant.features.refine and chat is not None
        if refining and (self._critic is None or self._refiner is None):
            raise PipelineConfigError("No critic configured for the refine feature")
        naturalizing = variant.features.naturalize and chat is not None
        if naturalizing and self._rewriter is None:
            raise PipelineConfigError("No rewriter configured for the naturalize feature")
        if self._rewriter is not None and prepared.rewrite_genre is not None:
            _ = self._rewriter.genre_template_id  # raises when the prompts folder lacks it
        return refining, naturalizing

    def _naturalize_pass(
        self,
        prepared: PreparedTranslation,
        request: TranslationRequest,
        chat: ChatModel,
        *,
        output: ModelCallOutput,
        refine: _RefinePass | None,
        checked: _Checked,
        text: str,
        extra: list[str],
        quality: _QualityTotals,
        threshold: float,
    ) -> tuple[_Checked, str, _NaturalizePass]:
        """Naturalize ``text`` (the draft, or refine's output) and check the result again.

        Returns the checks, the final text and what the pass did.
        """
        drafts = output.parts if refine is None or refine.parts is None else refine.parts
        naturalize = self._naturalize(prepared, request, chat, drafts, text)
        extra.extend(naturalize.warnings)
        if naturalize.parts is None:
            return checked, text, naturalize
        # Markdown is looked for in what the output is made of: the draft's answer, the
        # refiner's when it was used, and the rewrites that were kept (not the rejected
        # ones: the format gate rejects exactly those that add markup).
        kept = [
            text
            for text, changed in zip(naturalize.parts, naturalize.changed, strict=True)
            if changed
        ]
        used_refine = refine.raw if refine is not None and refine.parts is not None else None
        answers = [output.raw, used_refine, *kept]
        checked = self._recheck_naturalized(
            prepared,
            output,
            naturalize,
            raw="\n".join(answer for answer in answers if answer is not None),
            previous=checked,
            extra=extra,
            quality=quality,
            threshold=threshold,
        )
        return (
            checked,
            stages.assemble(prepared.segments, naturalize.parts, prepared.target),
            naturalize,
        )

    def _naturalize(
        self,
        prepared: PreparedTranslation,
        request: TranslationRequest,
        chat: ChatModel,
        drafts: list[str] | None,
        draft_text: str,
    ) -> _NaturalizePass:
        """Rewrite every segment natively, then keep each rewrite only if the guard passes.

        Each rewrite is checked against its own segment (`check_rewrite`, forbidden
        variants over the document's terms); the kept ones are then checked together on
        the whole text, and all dropped if that is worse than the draft (a value the draft
        put in a neighbouring segment, then lost). A check that raises rejects the rewrite
        (`GUARD_ERROR`). A rate limit keeps the draft with a warning, or is raised as
        `ModelCallError` when the pipeline was built to (an eval retries it); any other
        failure keeps the draft with a warning (`Rewriter.rewrite`).
        """
        rewriter = self._rewriter
        if rewriter is None:  # checked before the draft call
            raise PipelineConfigError("No rewriter configured for the naturalize feature")
        result = _NaturalizePass(
            report=NaturalizeReport(template=rewriter.template_id, draft=draft_text),
            changed=[False] * len(prepared.segments),
        )
        if drafts is None:
            result.warnings.append(NATURALIZE_SKIPPED_WARNING)
            return result
        result.report.sent = sum(1 for draft in drafts if draft.strip())  # blanks are not sent
        pack = pack_for(prepared.target) if resolve(request).features.language_pack else None
        example = None
        if pack is not None:
            example = pack.native_example_for(
                request.domain,
                request.genre,
                profile=prepared.target,
                exclude=request.memory_exclude,
            )
            result.report.genre = request.genre if request.genre in pack.genres else None
            result.report.pack, result.report.pack_status = pack.pack_id, pack.review.status
            result.report.native_example = example is not None
        _record_conventions(prepared, result.report)
        rewrite = self._run_rewriter(
            rewriter,
            prepared,
            request,
            chat,
            drafts=drafts,
            result=result,
            pack=pack.render() if pack is not None else None,
            native_example=example.text if example is not None else None,
        )
        result.report.template = rewrite.template_id
        result.report.usage = rewrite.usage
        result.raw = rewrite.raw
        result.warnings.extend(rewrite.warnings)

        rewrite.texts, rewrite.rewritten = _formatted_changes(
            prepared, rewrite.texts, rewrite.rewritten, drafts
        )
        final = list(drafts)
        with self._span("naturalize_guard"):
            verdicts = self._guard_segments(prepared, drafts, rewrite, final)
            unchecked = self._unchecked(prepared, drafts, final, verdicts)
        if self._meaning_checker is not None:
            self._check_meaning(
                self._meaning_checker,
                prepared,
                request,
                chat,
                drafts=drafts,
                final=final,
                verdicts=verdicts,
                result=result,
            )
            if result.report.meaning_check is not None:
                result.report.unchecked = unchecked
        with self._span("naturalize_guard") as span:
            accepted = [index for index, verdict in verdicts.items() if verdict.accepted]
            if accepted:
                problem = self._worse_document(prepared, drafts, final)
                if problem is not None:
                    for index in accepted:
                        verdicts[index] = GuardVerdict(accepted=False, reasons=(problem,))
                        final[index] = drafts[index]
            reasons: Counter[str] = Counter()
            for index, verdict in sorted(verdicts.items()):
                result.report.segments.append(
                    NaturalizeSegment(
                        index=index, accepted=verdict.accepted, reasons=list(verdict.reasons)
                    )
                )
                reasons.update(verdict.reasons)
                result.changed[index] = verdict.accepted
            report = result.report
            report.rewritten = len(report.segments)
            report.accepted = sum(result.changed)
            report.rejected = report.rewritten - report.accepted
            report.rejection_reasons = dict(sorted(reasons.items()))
            span.update(
                rewritten=report.rewritten,
                accepted=report.accepted,
                rejected=report.rejected,
                rejection_reasons=report.rejection_reasons,
                decisions=[segment.model_dump() for segment in report.segments],
            )
        if report.accepted:
            result.parts = final
        return result

    @classmethod
    def _unchecked(
        cls,
        prepared: PreparedTranslation,
        drafts: list[str],
        final: list[str],
        verdicts: Mapping[int, GuardVerdict],
    ) -> str:
        """The text the guard alone would give (`NaturalizeReport.unchecked`): ``final``, or
        the drafts when the accepted rewrites together make the document worse."""
        accepted = any(verdict.accepted for verdict in verdicts.values())
        worse = accepted and cls._worse_document(prepared, drafts, final) is not None
        return stages.assemble(prepared.segments, drafts if worse else final, prepared.target)

    @staticmethod
    def _guard_segments(
        prepared: PreparedTranslation, drafts: list[str], rewrite: Rewrite, final: list[str]
    ) -> dict[int, GuardVerdict]:
        """`check_rewrite` on each rewritten segment; ``final`` takes the accepted ones.

        A check that raises (no alignment for a looping rewrite) rejects with `GUARD_ERROR`.
        """
        terms = prepared.terms_by_segment
        verdicts: dict[int, GuardVerdict] = {}
        for index, (draft, text, rewritten) in enumerate(
            zip(drafts, rewrite.texts, rewrite.rewritten, strict=True)
        ):
            if not rewritten:
                continue
            try:
                verdict = check_rewrite(
                    prepared.segments[index].text,
                    draft,
                    text,
                    source_profile=prepared.source,
                    target_profile=prepared.target,
                    expected_terms=terms[index] if terms is not None else [],
                    glossary=prepared.glossary,
                    document_terms=prepared.terms,
                )
            except Exception:  # e.g. no alignment for a looping rewrite: keep the draft
                verdict = GuardVerdict(accepted=False, reasons=(GUARD_ERROR,))
            verdicts[index] = verdict
            if verdict.accepted:
                final[index] = text
        return verdicts

    def _check_meaning(
        self,
        checker: MeaningChecker,
        prepared: PreparedTranslation,
        request: TranslationRequest,
        chat: ChatModel,
        *,
        drafts: list[str],
        final: list[str],
        verdicts: dict[int, GuardVerdict],
        result: _NaturalizePass,
    ) -> None:
        """Check the accepted rewrites against their source (PAR-237); reject in place.

        One call, traced as a `naturalize_meaning` generation, on the meaning check's own
        model or else the request's. A flagged rewrite keeps its draft with `meaning:<kind>`,
        and so do its accepted neighbours (`with_neighbours`). A rate limit is raised as
        `ModelCallError` when the pipeline was built to (an eval retries the item); it and
        any other failure otherwise keep every draft (`MEANING_CHECK_ERROR`), since an
        unchecked rewrite is what the check is there to stop.
        """
        accepted = sorted(index for index, verdict in verdicts.items() if verdict.accepted)
        if not accepted:
            return
        items = [
            MeaningItem(index, prepared.segments[index].text, drafts[index], final[index])
            for index in accepted
        ]
        model = self._meaning_chat or chat
        with self._span("naturalize_meaning", kind="generation", segments=len(items)) as span:
            started = time.perf_counter()
            try:
                check = checker.check(
                    model,
                    items,
                    prepared.source,
                    prepared.target,
                    source_locale=prepared.pair.source_locale,
                    target_locale=prepared.pair.target_locale,
                    genre=_described_genre(prepared),
                )
            except Exception as exc:  # only a rate limit leaves the checker
                if self._naturalize_raises_rate_limits:
                    raise ModelCallError(f"{type(exc).__name__}: {exc}") from exc
                check = MeaningCheck(
                    verdicts=[MeaningVerdict(reason=MEANING_CHECK_ERROR)] * len(items),
                    model=None,
                    usage=Usage(),
                    template_id=checker.template_id,
                    warnings=[MEANING_CHECK_FAILED_WARNING.format(error=type(exc).__name__)],
                )
            finally:
                result.latency_ms += round((time.perf_counter() - started) * 1000)
            if check.model is not None:
                span.record_usage(check.model, check.usage)
            span.record_content(input=[item.rewrite for item in items], output=check.raw)
            reasons = with_neighbours(
                {
                    index: verdict.reason
                    for index, verdict in zip(accepted, check.verdicts, strict=True)
                }
            )
            span.update(
                pricing=check.usage.pricing,
                checked=len(items),
                rejected=sum(1 for reason in reasons.values() if reason),
                warnings=list(check.warnings),
            )
        report = result.report
        report.meaning_check = check.template_id
        report.meaning_checked = len(items)
        report.meaning_usage = check.usage
        result.warnings.extend(check.warnings)
        for index, reason in reasons.items():
            if reason is not None:
                verdicts[index] = GuardVerdict(accepted=False, reasons=(reason,))
                final[index] = drafts[index]

    @staticmethod
    def _worse_document(
        prepared: PreparedTranslation, drafts: list[str], candidate: list[str]
    ) -> str | None:
        """Why the candidate segments read worse than the drafts as one text, or None.

        ``document:<gate>`` for the first gate with new evidence on the whole text,
        ``document:terms`` for a document term hit lost or forbidden variant added, and
        `GUARD_ERROR` when a check raises.
        """
        source = " ".join(s.text for s in prepared.segments)
        before = stages.assemble(prepared.segments, drafts, prepared.target)
        after = stages.assemble(prepared.segments, candidate, prepared.target)
        try:
            gates = worse_gates(source, before, after, prepared.source, prepared.target)
            old = check_terms(prepared.terms, before, prepared.target, glossary=prepared.glossary)
            new = check_terms(prepared.terms, after, prepared.target, glossary=prepared.glossary)
        except Exception:
            return GUARD_ERROR
        if gates:
            return f"{DOCUMENT_WORSE}:{gates[0]}"
        if set(old.hit) - set(new.hit) or set(new.forbidden_used) - set(old.forbidden_used):
            return f"{DOCUMENT_WORSE}:terms"
        return None

    def _run_rewriter(
        self,
        rewriter: Rewriter,
        prepared: PreparedTranslation,
        request: TranslationRequest,
        chat: ChatModel,
        *,
        drafts: list[str],
        result: _NaturalizePass,
        pack: str | None = None,
        native_example: str | None = None,
    ) -> Rewrite:
        """The rewriter's answer, traced as a `naturalize` generation.

        ``pack`` and ``native_example``: the target language's translationese pack, rendered,
        and a native excerpt for the genre or domain (`language_pack`); None without.

        Only a rate limit leaves the rewriter: raised as `ModelCallError` when the pipeline
        was built with ``naturalize_raises_rate_limits``, else the drafts are kept with
        `NATURALIZE_FAILED_WARNING`.
        """
        features = resolve(request).features
        if not any(draft.strip() for draft in drafts):  # nothing to send: no call, no span
            return rewriter.rewrite(chat, drafts, prepared.target, target_locale="")
        with self._span("naturalize", kind="generation", segments=len(drafts)) as span:
            started = time.perf_counter()
            try:
                rewrite = rewriter.rewrite(
                    chat,
                    drafts,
                    prepared.target,
                    target_locale=prepared.pair.target_locale,
                    genre=_described_genre(prepared),
                    register=resolve_register(prepared.target, request.register_id)
                    if features.register
                    else None,
                    register_domain=request.domain,
                    preceding=(request.preceding_target or []) if features.window else [],
                    pack=pack,
                    native_example=native_example,
                    conventions=prepared.rewrite_genre,
                )
            except Exception as exc:  # only a rate limit leaves the rewriter
                if self._naturalize_raises_rate_limits:
                    raise ModelCallError(f"{type(exc).__name__}: {exc}") from exc
                # The draft already passed its checks: keep it rather than fail the block.
                kept = Rewrite(
                    texts=list(drafts),
                    rewritten=[False] * len(drafts),
                    model=None,
                    usage=Usage(),
                    template_id=rewriter.template_id
                    if prepared.rewrite_genre is None
                    else rewriter.genre_template_id,
                    warnings=[NATURALIZE_FAILED_WARNING.format(error=type(exc).__name__)],
                )
                span.update(warnings=list(kept.warnings))
                return kept
            finally:
                result.latency_ms = round((time.perf_counter() - started) * 1000)
            span.update(latency_ms=result.latency_ms)
            if rewrite.model is not None:
                span.record_usage(rewrite.model, rewrite.usage)
            span.record_content(input=drafts, output=rewrite.texts)
            span.update(
                pricing=rewrite.usage.pricing,
                pack=result.report.pack,
                segments_rewritten=sum(rewrite.rewritten),
                warnings=list(rewrite.warnings),
            )
            return rewrite

    def _recheck_naturalized(
        self,
        prepared: PreparedTranslation,
        output: ModelCallOutput,
        naturalize: _NaturalizePass,
        *,
        raw: str,
        previous: _Checked,
        extra: list[str],
        quality: _QualityTotals,
        threshold: float,
    ) -> _Checked:
        """Every check again on the naturalized text, so the flags describe the output.

        Segments whose rewrite was not kept keep their earlier quality score; only the
        accepted ones are re-scored. The refine pass's critique and draft carry over.
        """
        assert naturalize.parts is not None  # noqa: S101 - narrows the type for mypy
        text = stages.assemble(prepared.segments, naturalize.parts, prepared.target)
        with self._span("post_check"):
            checked = self._check(prepared, text, naturalize.parts, raw, output.warnings)
        for old, new, changed in zip(
            previous.signals, checked.signals, naturalize.changed, strict=True
        ):
            new.critique, new.draft = old.critique, old.draft
            if not changed:
                new.quality_score, new.quality_reason = old.quality_score, old.quality_reason
        rescore = [
            s for s, changed in zip(checked.signals, naturalize.changed, strict=True) if changed
        ]
        if self._quality is not None and rescore:
            self._add_quality(prepared, rescore, extra, quality)
        self._decide(checked, extra, threshold)
        return checked

    def _critique(
        self,
        critic: MqmCritic,
        prepared: PreparedTranslation,
        pairs: list[tuple[str, str]],
        *,
        terms: list[GlossaryTerm],
        fact_issues: list[FactIssue],
        result: _RefinePass,
    ) -> Critique | None:
        """The critic's answer; None (with a warning) when the call failed.

        A rate limit is raised as `ModelCallError`, so an eval retries the item. Traced as
        a `critique` generation: counts in attributes, the pairs and annotations only as
        content (PAR-167).
        """
        with self._span("critique", kind="generation", segments=len(pairs)) as span:
            span.record_content(input=[{"source": s, "draft": d} for s, d in pairs])
            started = time.perf_counter()
            try:
                critique = critic.critique(
                    pairs,
                    prepared.source,
                    prepared.target,
                    prepared.pair.source_locale,
                    prepared.pair.target_locale,
                    terms=terms,
                    fact_issues=fact_issues,
                )
            except Exception as exc:  # provider SDKs raise many types
                if is_rate_limit(exc):
                    raise ModelCallError(f"{type(exc).__name__}: {exc}") from exc
                result.warnings.append(
                    CRITIQUE_CALL_FAILED_WARNING.format(error=type(exc).__name__)
                )
                span.update(error=type(exc).__name__)
                return None
            finally:
                elapsed = round((time.perf_counter() - started) * 1000)
                result.latency_ms += elapsed
                span.update(latency_ms=elapsed)
            errors = [error for segment in critique.errors for error in segment]
            span.record_content(output=[[e.model_dump() for e in s] for s in critique.errors])
            span.record_usage(critique.model, critique.usage)
            span.update(
                pricing=critique.usage.pricing,
                parsed=critique.parsed,
                annotations=len(errors),
                annotations_by_category=dict(Counter(e.category for e in errors)),
                annotations_by_severity=dict(Counter(e.severity for e in errors)),
                segments_flagged=sum(bool(segment) for segment in critique.errors),
                warnings=list(critique.warnings),
            )
            return critique

    def _refine(
        self,
        prepared: PreparedTranslation,
        request: TranslationRequest,
        chat: ChatModel,
        output: ModelCallOutput,
        checked: _Checked,
        *,
        selected: list[int],
        scope: RefineScope,
    ) -> _RefinePass:
        """Critique the ``selected`` segments of the draft and fix what the critic flagged.

        A rate limit is raised as `ModelCallError` (an eval retries it); any other failure
        keeps the draft and adds a warning.
        """
        critic, refiner = self._critic, self._refiner
        if critic is None or refiner is None:  # checked before the draft call
            raise PipelineConfigError("No critic configured for the refine feature")
        count = len(prepared.segments)
        result = _RefinePass(
            report=RefineReport(
                scope=scope,
                min_severity=self._refine_min_severity,
                critic=f"{critic.name} {critic.template_id}",
                refine_template=refiner.template_id,
                draft=output.text,
            ),
            refined=[False] * count,
            critique=[None] * count,
        )
        if critic.model == chat.name:
            result.warnings.append(REFINE_SAME_MODEL_WARNING.format(model=chat.name))
        if output.parts is None:
            result.warnings.append(REFINE_SKIPPED_WARNING)
            return result
        if not selected:
            return result

        features = resolve(request).features
        drafts = output.parts
        pairs = [(prepared.segments[i].text, drafts[i]) for i in selected]
        # Context only where the draft prompt had it, so refine adds no context of its own.
        terms = (
            stages.merge_terms([prepared.terms_by_segment[i] for i in selected])
            if features.glossary and prepared.terms_by_segment is not None
            else []
        )
        fact_issues: list[FactIssue] = [
            issue for i in selected for issue in (checked.signals[i].facts or FactReport()).issues
        ]
        critique = self._critique(
            critic, prepared, pairs, terms=terms, fact_issues=fact_issues, result=result
        )
        if critique is None:
            return result
        result.report.critiqued = len(selected)
        result.report.critique_usage = critique.usage
        result.warnings.extend(critique.warnings)
        if not critique.parsed:  # nothing usable, which is not "no errors found"
            return result
        for index, errors in zip(selected, critique.errors, strict=True):
            result.critique[index] = errors

        refinement = self._run_refiner(
            refiner,
            chat,
            prepared,
            request,
            pairs=pairs,
            errors=critique.errors,
            terms=terms,
            register=features.register,
            result=result,
        )
        result.report.refine_usage = refinement.usage
        result.raw = refinement.raw
        result.warnings.extend(refinement.warnings)
        refinement.translations, refinement.refined = _formatted_changes(
            prepared,
            refinement.translations,
            refinement.refined,
            drafts,
            selected,
        )
        if not any(refinement.refined):
            return result
        final = list(drafts)
        for index, translation, done in zip(
            selected, refinement.translations, refinement.refined, strict=True
        ):
            if done:
                final[index] = translation
                result.refined[index] = True
        result.report.refined = sum(result.refined)
        result.parts = final
        return result

    def _run_refiner(
        self,
        refiner: Refiner,
        chat: ChatModel,
        prepared: PreparedTranslation,
        request: TranslationRequest,
        *,
        pairs: list[tuple[str, str]],
        errors: list[list[MqmError]],
        terms: list[GlossaryTerm],
        register: bool,
        result: _RefinePass,
    ) -> Refinement:
        """The refiner's answer, traced as a `refine` generation when it sends anything.

        Only a rate limit leaves the refiner; it is raised as `ModelCallError`.
        """

        def call() -> Refinement:
            started = time.perf_counter()
            try:
                return refiner.refine(
                    chat,
                    pairs,
                    errors,
                    prepared.source,
                    prepared.target,
                    source_locale=prepared.pair.source_locale,
                    target_locale=prepared.pair.target_locale,
                    glossary=terms,
                    register=resolve_register(prepared.target, request.register_id)
                    if register
                    else None,
                    register_domain=request.domain,
                    min_severity=self._refine_min_severity,
                )
            except Exception as exc:  # only a rate limit leaves the refiner
                raise ModelCallError(f"{type(exc).__name__}: {exc}") from exc
            finally:
                result.latency_ms += round((time.perf_counter() - started) * 1000)

        sent = sum(bool(flagged(segment, self._refine_min_severity)) for segment in errors)
        if not sent:  # no call, so no generation span
            return call()
        with self._span("refine", kind="generation", segments=sent) as span:
            before = result.latency_ms
            refinement = call()
            span.update(latency_ms=result.latency_ms - before)
            if refinement.model is not None:
                span.record_usage(refinement.model, refinement.usage)
            span.record_content(
                output=[
                    text
                    for text, done in zip(refinement.translations, refinement.refined, strict=True)
                    if done
                ]
            )
            span.update(
                pricing=refinement.usage.pricing,
                segments_changed=sum(refinement.refined),
                warnings=list(refinement.warnings),
            )
            return refinement

    def _estimate_quality(
        self,
        prepared: PreparedTranslation,
        signals: list[SegmentSignals],
        warnings: list[str],
    ) -> tuple[Usage, str]:
        """Score each translated segment in place; a failing estimate only adds a warning.

        Segments without their own translation (numbering lost) are not sent.
        """
        assert self._quality is not None  # noqa: S101 - narrows the type for mypy; an invariant, not input validation
        scored = [s for s in signals if s.translation is not None]
        label = self._quality.name
        with self._span("quality_estimate", kind="generation", segments=len(scored)) as span:
            try:
                estimate = self._quality.estimate(
                    [(s.source, s.translation or "") for s in scored],
                    prepared.source,
                    prepared.target,
                    prepared.pair.source_locale,
                    prepared.pair.target_locale,
                )
            except Exception as exc:  # the translation stands; the segments stay unscored
                warnings.append(QUALITY_ESTIMATE_FAILED_WARNING.format(error=type(exc).__name__))
                span.update(error=type(exc).__name__)
                return Usage(), label
            span.record_usage(estimate.model, estimate.usage)
        for signal, quality in zip(scored, estimate.scores, strict=True):
            if quality is not None:
                signal.quality_score = quality.score
                signal.quality_reason = quality.reason
        warnings.extend(estimate.warnings)
        if estimate.template_id:
            label = f"{label} {estimate.template_id}"
        return estimate.usage, label

    def _call_llm(
        self, prepared: PreparedTranslation, prompt: BuiltPrompt, chat: ChatModel
    ) -> ModelCallOutput:
        completion = chat.complete(prompt.system, prompt.user)
        parts = parse_numbered_output(completion.text, len(prepared.segments))
        if parts is None:
            # Never guess an alignment: keep the raw output and say so.
            raw = "\n".join(
                line.split("] ", 1)[-1] if line.lstrip().startswith("[") else line
                for line in completion.text.strip().splitlines()
            )
            return ModelCallOutput(
                text=raw,
                model=completion.model,
                usage=completion.usage,
                parts=None,
                raw=completion.text,
                warnings=[NUMBERING_WARNING],
            )
        return ModelCallOutput(
            text=stages.assemble(prepared.segments, parts, prepared.target),
            model=completion.model,
            usage=completion.usage,
            parts=parts,
            raw=completion.text,
        )

    def _call_machine(self, prepared: PreparedTranslation, name: str | None) -> ModelCallOutput:
        machine = self._machines.get(name or "")
        if machine is None:
            raise PipelineConfigError(f"No machine translator configured for this mode ({name})")
        output = machine.translate(
            [s.text for s in prepared.segments],
            prepared.pair.source_lang,
            prepared.pair.target_lang,
            prepared.pair.target_locale,
        )
        return ModelCallOutput(
            text=stages.assemble(prepared.segments, output.texts, prepared.target),
            model=output.model,
            usage=output.usage,
            parts=list(output.texts),
        )


def _formatted(prepared: PreparedTranslation, output: ModelCallOutput) -> ModelCallOutput:
    """``output`` in the genre's formatting (`locale_formatting`); itself without a formatter.

    ``raw`` stays the model's own answer. One that lost its numbering is formatted whole.
    """
    formatter = prepared.formatter
    if formatter is None:
        return output
    if output.parts is None:
        return replace(output, text=formatter.apply(output.text))
    parts = formatter.apply_parts(output.parts, [s.block_index for s in prepared.segments])
    text = stages.assemble(prepared.segments, parts, prepared.target)
    return replace(output, text=text, parts=parts)


def _formatted_changes(
    prepared: PreparedTranslation,
    texts: list[str],
    changed: list[bool],
    drafts: list[str],
    selected: list[int] | None = None,
) -> tuple[list[str], list[bool]]:
    """A second pass's ``texts`` in the genre's formatting, and which of them still change
    their draft: one that only undid the (already formatted) draft's formatting does not.

    ``drafts`` is every segment's draft; ``selected`` the segments ``texts`` are for (None =
    all). The others are read too, since code can start in one segment and end in the next.
    """
    formatter = prepared.formatter
    if formatter is None:
        return texts, changed
    indexes = range(len(drafts)) if selected is None else selected
    document = list(drafts)
    for index, text, done in zip(indexes, texts, changed, strict=True):
        if done:
            document[index] = text
    rewritten = {index for index, done in zip(indexes, changed, strict=True) if done}
    document = formatter.apply_parts(
        document, [s.block_index for s in prepared.segments], only=rewritten
    )
    formatted = [
        document[index] if done else text
        for index, text, done in zip(indexes, texts, changed, strict=True)
    ]
    return formatted, [
        done and document[index] != drafts[index]
        for index, done in zip(indexes, changed, strict=True)
    ]


def _conventions(request: TranslationRequest, features: ModeFeatures) -> GenreConventions | None:
    """What ``request``'s prompts show of its genre; None when they show nothing."""
    return conventions_for(
        get_profile(request.target_lang),
        request.genre,
        request.domain,
        exclude=request.memory_exclude,
        in_translate_prompt=features.genre_conventions,
        in_rewrite_prompt=features.genre_rewrite,
    )


def _record_conventions(prepared: PreparedTranslation, report: NaturalizeReport) -> None:
    """Name the genre entry the naturalize prompt shows (`genre_rewrite`) in its report."""
    if prepared.conventions is None or prepared.rewrite_genre is None:
        return
    shown = prepared.conventions.report
    report.genre = shown.genre
    report.pack, report.pack_status = shown.pack, shown.pack_status
    report.native_example = shown.native_examples > 0


def _genre_warnings(prepared: PreparedTranslation, features: ModeFeatures) -> list[str]:
    """`genre_warning` for this request, as a list: empty when there is nothing to say."""
    warning = genre_warning(
        prepared.request.genre,
        prepared.target,
        language_pack=features.language_pack,
        locale_formatting=features.locale_formatting,
        conventions=features.genre_conventions or features.genre_rewrite,
    )
    return [] if warning is None else [warning]


def _window(request: TranslationRequest) -> DocumentWindow:
    """The request's neighbouring text for the `window` feature."""
    return DocumentWindow(
        preceding_source=request.preceding_source or (),
        preceding_target=request.preceding_target or (),
        following_source=request.following_source or (),
    )


def _defined_glossary_terms(request: TranslationRequest, pair: LangPair) -> list[GlossaryTerm]:
    """The request's defined terms as glossary terms, so the matcher and checker apply."""
    return [
        GlossaryTerm(
            term_id=term.source_term,
            source_lang=pair.source_lang,
            target_lang=pair.target_lang,
            domain=request.domain or "",
            source_term=term.source_term,
            target_term=term.target_term,
        )
        for term in request.defined_terms or []
        if term.source_term.strip() and term.target_term.strip()
    ]
