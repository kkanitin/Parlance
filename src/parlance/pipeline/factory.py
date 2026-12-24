"""Builds a `TranslationPipeline` from settings (shared by CLI, API and eval)."""

from collections.abc import Callable, Collection, Iterable
from pathlib import Path

from pydantic import SecretStr

from parlance.config import Settings
from parlance.db import get_engine
from parlance.glossary.importer import read_glossary_csv, reverse_terms
from parlance.glossary.repository import (
    GlossaryRepository,
    InMemoryGlossaryRepository,
    PostgresGlossaryRepository,
)
from parlance.naturalize.meaning import DEFAULT_VERSION as MEANING_VERSION
from parlance.naturalize.meaning import TEMPLATE_NAME as MEANING_TEMPLATE
from parlance.naturalize.meaning import MeaningChecker
from parlance.naturalize.rewriter import DEFAULT_VERSION as REWRITE_VERSION
from parlance.naturalize.rewriter import TEMPLATE_NAME as REWRITE_TEMPLATE
from parlance.naturalize.rewriter import Rewriter
from parlance.pipeline.runner import TranslationPipeline
from parlance.pipeline.shared_answers import SharedAnswers
from parlance.prompt_template import PromptBuilder
from parlance.quality.estimator import QualityEstimator
from parlance.quality.llm_judge import LLMJudgeEstimator
from parlance.refine.critic import MqmCritic
from parlance.refine.refiner import Refiner
from parlance.scoring.metrics import Metrics, build_metrics
from parlance.scoring.scorer import Scorer
from parlance.tracing import Tracer, build_tracer
from parlance.translation_memory.embedder import build_embedder
from parlance.translation_memory.importer import read_memory_file, reverse_entries
from parlance.translation_memory.repository import (
    EmptyTranslationMemoryRepository,
    InMemoryTranslationMemoryRepository,
    PostgresTranslationMemoryRepository,
    TranslationMemoryRepository,
    WritableTranslationMemoryRepository,
)
from parlance.translators.base import ChatModel, SegmentTranslator
from parlance.translators.deepl import DeepLTranslator
from parlance.translators.google_translate import GoogleTranslator
from parlance.translators.litellm_chat import LiteLLMChatModel


def build_glossary(glossary_csv: Path | None) -> GlossaryRepository:
    """Postgres by default; a CSV (both directions) for DB-less runs such as CI."""
    if glossary_csv is None:
        return PostgresGlossaryRepository(get_engine())
    terms = read_glossary_csv(glossary_csv)
    return InMemoryGlossaryRepository(terms + reverse_terms(terms))


def memory_source(memory_file: Path | None, glossary_csv: Path | None) -> str:
    """Where the translation memory comes from: a file path, "postgres" or "none".

    A DB-less run (``--glossary-csv``) without ``--memory-file`` has no memory,
    so CI never needs Postgres.
    """
    if memory_file is not None:
        return memory_file.as_posix()
    return "none" if glossary_csv is not None else "postgres"


def build_memory(
    settings: Settings, memory_file: Path | None = None, glossary_csv: Path | None = None
) -> TranslationMemoryRepository:
    """Postgres by default; a file (both directions, in memory) for DB-less runs."""
    source = memory_source(memory_file, glossary_csv)
    if source == "none":
        return EmptyTranslationMemoryRepository()
    embedder = build_embedder(settings.embedder)
    if memory_file is not None:
        entries = read_memory_file(memory_file)
        return InMemoryTranslationMemoryRepository(
            embedder, entries + reverse_entries(entries), min_score=settings.memory_min_score
        )
    return PostgresTranslationMemoryRepository(
        get_engine(), embedder, min_score=settings.memory_min_score
    )


def build_writable_memory(settings: Settings) -> WritableTranslationMemoryRepository:
    """The Postgres memory that reviews are written back to (CLI ``review`` and API).

    There is no file-backed variant: a ``--memory-file`` repository lives only for
    one process, so a review written to it would be lost.
    """
    return PostgresTranslationMemoryRepository(
        get_engine(), build_embedder(settings.embedder), min_score=settings.memory_min_score
    )


def build_chat_model(settings: Settings, model: str) -> ChatModel:
    """A LiteLLM chat model for ``model`` with its own endpoint (see `Settings.api_base_for`)."""
    return LiteLLMChatModel(
        model=model,
        temperature=settings.llm_temperature,
        timeout_seconds=settings.llm_timeout_seconds,
        num_retries=settings.llm_num_retries,
        api_base=settings.api_base_for(model),
        usd_per_1k_input_tokens=settings.llm_usd_per_1k_input_tokens,
        usd_per_1k_output_tokens=settings.llm_usd_per_1k_output_tokens,
        completion_kwargs=settings.completion_params_for(model),
        prompt_cache=settings.prompt_cache,
    )


def build_pipeline(
    settings: Settings,
    glossary_csv: Path | None = None,
    machines: Collection[str] = (),
    memory_file: Path | None = None,
    memory: TranslationMemoryRepository | None = None,
    *,
    models: Iterable[str] = (),
    tracer: Tracer | None = None,
    quality_estimate: bool | None = None,
    naturalize_raises_rate_limits: bool = False,
    share_answers: bool = False,
) -> TranslationPipeline:
    """Wire real back-ends. A machine translator (``machines``: google, deepl) is created
    only when asked for, since each needs a key.

    One chat model is built per distinct model: the default, the configured
    `llm_models`/`llm_api_bases`, and ``models`` (what an eval run's variants
    name). Requests naming any other model are refused.

    Pass ``memory`` to reuse an already built repository (the eval CLI does, to
    record its snapshot without loading the embedder twice). The tracer defaults
    to `build_tracer(settings)`: Langfuse when its keys are set, else none.
    ``quality_estimate`` overrides `Settings.quality_estimate` (a CLI flag).
    ``naturalize_raises_rate_limits``: a rate-limited naturalize rewrite is raised (the
    eval, which retries items) instead of keeping the draft with a warning.
    ``share_answers``: every model the pipeline calls (translator, critic, meaning check,
    quality judge) answers an identical prompt once (`SharedAnswers`, for an eval that
    compares passes on the same draft).
    """

    def chat(model: str) -> ChatModel:
        built = build_chat_model(settings, model)
        return SharedAnswers(built) if share_answers else built

    extra = [
        m for m in dict.fromkeys([*settings.configured_models, *models]) if m != settings.llm_model
    ]
    return TranslationPipeline(
        glossary=build_glossary(glossary_csv),
        memory=memory or build_memory(settings, memory_file, glossary_csv),
        prompt_builder=PromptBuilder(
            settings.prompt_templates, document_version=settings.document_template_version
        ),
        chat_model=chat(settings.llm_model),
        chat_models={model: chat(model) for model in extra},
        machine_translators={name: build_machine_translator(settings, name) for name in machines},
        tracer=tracer or build_tracer(settings),
        memory_limit=settings.memory_limit,
        quality_estimator=build_quality_estimator(settings, chat)
        if (settings.quality_estimate if quality_estimate is None else quality_estimate)
        else None,
        review_threshold=settings.review_threshold,
        # Built always (no call until a request asks for the `refine` feature).
        critic=build_critic(settings, chat=chat),
        refiner=Refiner(settings.prompt_templates),
        refine_scope=settings.refine_scope,
        refine_min_severity=settings.refine_min_severity,
        # Built when its template and the meaning check's exist (no call until a request
        # asks for `naturalize`): a prompts folder made before PAR-220 or PAR-237 still
        # builds, and only naturalize is refused, never run with its rewrites unchecked.
        rewriter=_rewriter(settings),
        naturalize_raises_rate_limits=naturalize_raises_rate_limits,
        # The meaning check on accepted rewrites (PAR-237).
        meaning_checker=_meaning_checker(settings),
        meaning_chat_model=chat(settings.naturalize_meaning_model)
        if settings.naturalize_meaning_model
        else None,
    )


def _rewriter(settings: Settings) -> Rewriter | None:
    """The naturalize rewriter; None when the prompts folder lacks the naturalize template
    or the meaning check's: a rewrite is never kept without its meaning check (PAR-237)."""
    folder = settings.prompt_templates
    templates = (
        f"{REWRITE_TEMPLATE}.{REWRITE_VERSION}.md",
        f"{MEANING_TEMPLATE}.{MEANING_VERSION}.md",
    )
    if not all((folder / name).is_file() for name in templates):
        return None
    return Rewriter(folder)


def _meaning_checker(settings: Settings) -> MeaningChecker | None:
    """The naturalize meaning check; None when the prompts folder has no template for it."""
    template = settings.prompt_templates / f"{MEANING_TEMPLATE}.{MEANING_VERSION}.md"
    return MeaningChecker(settings.prompt_templates) if template.is_file() else None


def build_machine_translator(settings: Settings, name: str) -> SegmentTranslator:
    """The machine translator ``name`` (``ModeFeatures.machine``); raises its error when
    its key is not set."""
    if name == "google":
        return GoogleTranslator(_secret(settings.google_translate_api_key))
    if name == "deepl":
        return DeepLTranslator(
            _secret(settings.deepl_api_key),
            model_type=settings.deepl_model_type,
            usd_per_million_characters=settings.deepl_usd_per_million_characters,
        )
    raise ValueError(f"unknown machine translator {name!r}")


def configured_machines(settings: Settings) -> set[str]:
    """The machine translators whose key is set (what the API server builds)."""
    keys = {"google": settings.google_translate_api_key, "deepl": settings.deepl_api_key}
    return {name for name, key in keys.items() if key is not None}


def _secret(value: SecretStr | None) -> str | None:
    return None if value is None else value.get_secret_value()


def build_quality_estimator(
    settings: Settings, chat: Callable[[str], ChatModel] | None = None
) -> QualityEstimator:
    """The LLM judge on `Settings.judge_model` (default: the translation model).

    ``chat`` builds its chat model from the name (default: `build_chat_model`).
    """
    model = settings.judge_model or settings.llm_model
    return LLMJudgeEstimator(
        chat(model) if chat else build_chat_model(settings, model),
        settings.prompt_templates,
    )


def build_scorer(
    settings: Settings,
    tracer: Tracer | None = None,
    *,
    glossary: GlossaryRepository | None = None,
    with_critic: bool = True,
    metrics: Metrics | None = None,
) -> Scorer:
    """The translation scorer (PAR-188): Postgres glossary, critique.v2 critic, metrics.

    ``glossary`` replaces the Postgres glossary (`eval-score` passes the glossary its run
    used); ``with_critic=False`` leaves the MQM layer out (no model call); ``metrics``
    replaces `build_metrics(settings)` (`eval-score` caches them across judge repeats).
    Nothing connects
    or downloads here: the glossary is read, the critic called and COMET loaded on the
    first request that needs them.
    """
    return Scorer(
        glossary=glossary if glossary is not None else build_glossary(None),
        critic=build_critic(settings, "v2") if with_critic else None,
        metrics=metrics or build_metrics(settings),
        weights=settings.scoring_weights,
        severity_weights=settings.mqm_severity_weights,
        terminology_weights=settings.scoring_terminology_weights,
        critical_cap=settings.scoring_critical_cap,
        tracer=tracer,
    )


def build_critic(
    settings: Settings, version: str = "v1", *, chat: Callable[[str], ChatModel] | None = None
) -> MqmCritic:
    """The MQM critic on `Settings.critic_model` (PAR-164), with critique.<version>.

    Built here with its own chat model, not looked up through the pipeline's models, so
    the pipeline never refuses it (`UnknownModelError`) for not being a translation model.
    The refine pass uses v1; translation scoring uses v2 (PAR-194). ``chat`` builds the
    chat model from its name (default: `build_chat_model`).
    """
    model = settings.critic_model
    return MqmCritic(
        chat(model) if chat else build_chat_model(settings, model),
        settings.prompt_templates,
        version,
    )
