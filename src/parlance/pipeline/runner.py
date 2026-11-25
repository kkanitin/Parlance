"""Composes the stages: segment → glossary lookup → memory retrieval → prompt →
model call → post-check → result with metadata.

The runner only branches on *mode features*, never on language.
"""

import time
from collections.abc import Mapping
from dataclasses import dataclass, field

from parlance.errors import RequestError
from parlance.fact_check import check_facts
from parlance.glossary.repository import DomainSource, GlossaryRepository
from parlance.models import (
    GlossaryTerm,
    LangPair,
    ReviewSummary,
    Segment,
    SegmentSignals,
    TranslationMemoryMatch,
    TranslationRequest,
    TranslationResult,
    Usage,
)
from parlance.pipeline import stages
from parlance.pipeline.modes import Variant, resolve
from parlance.pipeline.output_check import check_output
from parlance.pipeline.prompt_builder import BuiltPrompt, PromptBuilder, parse_numbered_output
from parlance.pipeline.segment_signals import build_segment_signals
from parlance.pipeline.term_checker import check_terms
from parlance.profiles import LanguageProfile, get_profile, resolve_register
from parlance.quality.confidence import DEFAULT_REVIEW_THRESHOLD, assess
from parlance.quality.estimator import QualityEstimator
from parlance.sources.base import Document, Source
from parlance.sources.plain_text import PlainTextSource
from parlance.tracing import NoopTracer, Tracer
from parlance.translation_memory.repository import TranslationMemoryRepository
from parlance.translators.base import ChatModel, SegmentTranslator

# Warning on a result whose model broke the `[n]` numbering; the eval summary counts it.
NUMBERING_WARNING = "segment numbering not preserved"
# Warning when the quality estimate call fails (the translation is still returned).
QUALITY_ESTIMATE_FAILED_WARNING = "quality estimate failed ({error})"


class PipelineConfigError(RuntimeError):
    """A mode was requested whose back-end is not configured."""


class UnknownModelError(RequestError):
    """A request named a model this pipeline was not built with."""


class EmptyInputError(RequestError):
    """The request has no text to translate."""


class ModelCallError(RuntimeError):
    """The LLM or machine-translation back-end failed (auth, timeout, rate limit...)."""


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


@dataclass(frozen=True)
class ModelCallOutput:
    """What one model call returned, from the LLM or the machine translator."""

    text: str  # the translation, reassembled from the segments
    model: str
    usage: Usage
    parts: list[str] | None  # per-segment translations; None if the numbering broke
    raw: str | None = None  # the LLM's answer before reassembly; None for machine translation
    warnings: list[str] = field(default_factory=list)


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
        machine_translator: SegmentTranslator | None = None,
        tracer: Tracer | None = None,
        memory_limit: int = 3,
        quality_estimator: QualityEstimator | None = None,
        review_threshold: float = DEFAULT_REVIEW_THRESHOLD,
    ) -> None:
        self._glossary = glossary
        self._memory = memory
        self._prompts = prompt_builder
        self._chat = chat_model
        # Models a request may name besides the default (keyed by LiteLLM model string).
        # Never built on demand: a request cannot make the server call an arbitrary model.
        self._chat_models = dict(chat_models or {})
        self._machine = machine_translator
        self._tracer = tracer or NoopTracer()
        self._memory_limit = memory_limit
        # Reference-free quality estimate (PAR-65); None = off: no extra call, no cost.
        self._quality = quality_estimator
        self._review_threshold = review_threshold  # default for requests that name none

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

    @property
    def quality_estimator_info(self) -> dict[str, str | None] | None:
        """What scores segments (name and prompt), for manifests; None when it is off."""
        if self._quality is None:
            return None
        return {
            "estimator": self._quality.name,
            "template": getattr(self._quality, "template_id", None),
        }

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
        """Id of the prompt template used by LLM modes."""
        return self._prompts.template.template_id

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

        with self._tracer.span("segment"):
            document: Document = (source or PlainTextSource(request.text)).load()
            segments = stages.segment(document, source_profile)

        with self._tracer.span("glossary_lookup"):
            glossary = self._glossary.terms_for(pair, request.domain)
            terms_by_segment = stages.lookup_terms_by_segment(segments, glossary, source_profile)
            terms = stages.merge_terms(terms_by_segment)

        memory: list[TranslationMemoryMatch] = []
        memory_by_segment: list[list[TranslationMemoryMatch]] | None = None
        if features.memory and self._memory_limit > 0:
            with self._tracer.span("translation_memory_retrieval"):
                retrieval = stages.retrieve_memory_detailed(
                    segments,
                    self._memory,
                    pair,
                    request.domain,
                    self._memory_limit,
                    exclude=request.memory_exclude,
                )
                memory, memory_by_segment = retrieval.examples, retrieval.per_segment

        prompt = None
        if features.engine == "llm":
            with self._tracer.span("build_prompt"):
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
            source_lang=request.source_lang,
            target_lang=request.target_lang,
            domain=request.domain,
        ) as span:
            result = self._translate(request, variant, source)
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
        started = time.perf_counter()
        with self._tracer.span(
            "model_call",
            kind="generation",
            mode=variant.label,
            prompt_version=prepared.prompt.template_id if prepared.prompt else None,
            segments=len(prepared.segments),
        ) as span:
            try:
                if prepared.prompt is None or chat is None:
                    output = self._call_machine(prepared)
                else:
                    output = self._call_llm(prepared, prepared.prompt, chat)
            except PipelineConfigError:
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

        with self._tracer.span("post_check"):
            report = check_terms(
                prepared.terms, output.text, prepared.target, glossary=prepared.glossary
            )
            source_text = " ".join(s.text for s in prepared.segments)
            facts = check_facts(source_text, output.text, prepared.source, prepared.target)
            warnings = output.warnings + check_output(
                source_text, output.text, prepared.source, prepared.target, raw_output=output.raw
            )
            segment_signals = build_segment_signals(
                prepared.segments,
                translations=output.parts,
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

        usage = output.usage
        quality_usage: Usage | None = None
        quality_estimator: str | None = None
        if self._quality is not None:
            quality_usage, quality_estimator = self._estimate_quality(
                prepared, segment_signals, warnings
            )
            usage = usage + quality_usage

        threshold = (
            self._review_threshold if request.review_threshold is None else request.review_threshold
        )
        for signal in segment_signals:
            decision = assess(signal, warnings, threshold, report.missed, facts)
            signal.confidence = decision.confidence
            signal.needs_review = decision.needs_review
            signal.reasons = decision.reasons
        review = ReviewSummary(
            flagged=sum(bool(s.needs_review) for s in segment_signals),
            total=len(segment_signals),
            threshold=threshold,
        )

        return TranslationResult(
            text=output.text,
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
            terms=report,
            facts=facts,
            matched_terms=prepared.terms,
            memory=prepared.memory,
            warnings=warnings,
            segment_signals=segment_signals,
            quality_usage=quality_usage,
            quality_estimator=quality_estimator,
            review=review,
        )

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
        with self._tracer.span("quality_estimate", kind="generation", segments=len(scored)) as span:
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

    def _call_machine(self, prepared: PreparedTranslation) -> ModelCallOutput:
        if self._machine is None:
            raise PipelineConfigError("No machine translator configured for this mode")
        output = self._machine.translate(
            [s.text for s in prepared.segments],
            prepared.pair.source_lang,
            prepared.pair.target_lang,
        )
        return ModelCallOutput(
            text=stages.assemble(prepared.segments, output.texts, prepared.target),
            model=output.model,
            usage=output.usage,
            parts=list(output.texts),
        )
