"""Builds a `TranslationPipeline` from settings (shared by CLI, API and eval)."""

from pathlib import Path

from parlance.config import Settings
from parlance.db import get_engine
from parlance.glossary.importer import read_glossary_csv, reverse_terms
from parlance.glossary.repository import (
    GlossaryRepository,
    InMemoryGlossaryRepository,
    PostgresGlossaryRepository,
)
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import TranslationPipeline
from parlance.translation_memory.embedder import build_embedder
from parlance.translation_memory.importer import read_memory_file, reverse_entries
from parlance.translation_memory.repository import (
    EmptyTranslationMemoryRepository,
    InMemoryTranslationMemoryRepository,
    PostgresTranslationMemoryRepository,
    TranslationMemoryRepository,
)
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


def build_pipeline(
    settings: Settings,
    glossary_csv: Path | None = None,
    with_google: bool = False,
    memory_file: Path | None = None,
    memory: TranslationMemoryRepository | None = None,
) -> TranslationPipeline:
    """Wire real back-ends. Google is created only when asked for (needs a key).

    Pass ``memory`` to reuse an already built repository (the eval CLI does, to
    record its snapshot without loading the embedder twice).
    """
    return TranslationPipeline(
        glossary=build_glossary(glossary_csv),
        memory=memory or build_memory(settings, memory_file, glossary_csv),
        prompt_builder=PromptBuilder(settings.prompts_dir),
        chat_model=LiteLLMChatModel(
            model=settings.llm_model,
            temperature=settings.llm_temperature,
            timeout_seconds=settings.llm_timeout_seconds,
            num_retries=settings.llm_num_retries,
            api_base=settings.llm_api_base,
        ),
        machine_translator=GoogleTranslator(settings.google_translate_api_key)
        if with_google
        else None,
        memory_limit=settings.memory_limit,
    )
