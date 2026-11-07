"""Composes the stages: segment → glossary lookup → memory retrieval → prompt →
model call → post-check → result with metadata.

The runner only branches on *mode features*, never on language.
"""

import time
from dataclasses import dataclass

from parlance.glossary.repository import GlossaryRepository
from parlance.models import (
    GlossaryTerm,
    LangPair,
    Segment,
    TranslationMemoryMatch,
    TranslationRequest,
    TranslationResult,
    Usage,
)
from parlance.pipeline import stages
from parlance.pipeline.modes import resolve
from parlance.pipeline.prompt_builder import BuiltPrompt, PromptBuilder, parse_numbered_output
from parlance.pipeline.term_checker import check_terms
from parlance.profiles import LanguageProfile, get_profile, resolve_register
from parlance.sources.base import Document, Source
from parlance.sources.plain_text import PlainTextSource
from parlance.tracing import NoopTracer, Tracer
from parlance.translation_memory.repository import TranslationMemoryRepository
from parlance.translators.base import ChatModel, SegmentTranslator


class PipelineConfigError(RuntimeError):
    """A mode was requested whose back-end is not configured."""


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
    memory: list[TranslationMemoryMatch]  # examples put in the prompt (empty unless `memory`)
    prompt: BuiltPrompt | None  # None for machine-translation modes


class TranslationPipeline:
    """Translate requests with the configured repositories and back-ends."""

    def __init__(
        self,
        *,
        glossary: GlossaryRepository,
        memory: TranslationMemoryRepository,
        prompt_builder: PromptBuilder,
        chat_model: ChatModel | None = None,
        machine_translator: SegmentTranslator | None = None,
        tracer: Tracer | None = None,
        memory_limit: int = 3,
    ) -> None:
        self._glossary = glossary
        self._memory = memory
        self._prompts = prompt_builder
        self._chat = chat_model
        self._machine = machine_translator
        self._tracer = tracer or NoopTracer()
        self._memory_limit = memory_limit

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
            terms = stages.lookup_terms(
                segments, self._glossary.terms_for(pair, request.domain), source_profile
            )

        memory: list[TranslationMemoryMatch] = []
        if features.memory and self._memory_limit > 0:
            with self._tracer.span("translation_memory_retrieval"):
                memory = stages.retrieve_memory(
                    segments,
                    self._memory,
                    pair,
                    request.domain,
                    self._memory_limit,
                    exclude=request.memory_exclude,
                )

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
            memory=memory,
            prompt=prompt,
        )

    def translate(
        self, request: TranslationRequest, source: Source | None = None
    ) -> TranslationResult:
        """Full run, including the model call and terminology post-check."""
        variant = resolve(request)
        prepared = self.prepare(request, source)
        if not prepared.segments:
            raise ValueError("Nothing to translate: input is empty")

        warnings: list[str] = []
        started = time.perf_counter()
        with self._tracer.span("model_call", mode=variant.label):
            try:
                if prepared.prompt is None:
                    text, model, usage = self._call_machine(prepared)
                else:
                    text, model, usage, warnings = self._call_llm(prepared, prepared.prompt)
            except PipelineConfigError:
                raise
            except Exception as exc:  # provider SDKs raise many types; normalize them
                raise ModelCallError(f"{type(exc).__name__}: {exc}") from exc
        latency_ms = round((time.perf_counter() - started) * 1000)

        with self._tracer.span("post_check"):
            report = check_terms(prepared.terms, text, prepared.target)

        return TranslationResult(
            text=text,
            mode=variant.label,
            features=variant.features.enabled,
            lang_pair=str(prepared.pair),
            domain=request.domain,
            register_id=request.register_id or prepared.target.default_register,
            model=model,
            prompt_version=prepared.prompt.template_id if prepared.prompt else None,
            latency_ms=latency_ms,
            usage=usage,
            segments=len(prepared.segments),
            terms=report,
            memory=prepared.memory,
            warnings=warnings,
        )

    def _call_llm(
        self, prepared: PreparedTranslation, prompt: BuiltPrompt
    ) -> tuple[str, str, Usage, list[str]]:
        if self._chat is None:
            raise PipelineConfigError("No LLM configured")
        completion = self._chat.complete(prompt.system, prompt.user)
        parts = parse_numbered_output(completion.text, len(prepared.segments))
        if parts is None:
            # Never guess an alignment: keep the raw output and say so.
            raw = "\n".join(
                line.split("] ", 1)[-1] if line.lstrip().startswith("[") else line
                for line in completion.text.strip().splitlines()
            )
            return raw, completion.model, completion.usage, ["segment numbering not preserved"]
        text = stages.assemble(prepared.segments, parts, prepared.target)
        return text, completion.model, completion.usage, []

    def _call_machine(self, prepared: PreparedTranslation) -> tuple[str, str, Usage]:
        if self._machine is None:
            raise PipelineConfigError("No machine translator configured for this mode")
        output = self._machine.translate(
            [s.text for s in prepared.segments],
            prepared.pair.source_lang,
            prepared.pair.target_lang,
        )
        text = stages.assemble(prepared.segments, output.texts, prepared.target)
        return text, output.model, output.usage
