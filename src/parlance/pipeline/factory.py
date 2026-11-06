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
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from parlance.translators.google_translate import GoogleTranslator
from parlance.translators.litellm_chat import LiteLLMChatModel


def build_glossary(glossary_csv: Path | None) -> GlossaryRepository:
    """Postgres by default; a CSV (both directions) for DB-less runs such as CI."""
    if glossary_csv is None:
        return PostgresGlossaryRepository(get_engine())
    terms = read_glossary_csv(glossary_csv)
    return InMemoryGlossaryRepository(terms + reverse_terms(terms))


def build_pipeline(
    settings: Settings, glossary_csv: Path | None = None, with_google: bool = False
) -> TranslationPipeline:
    """Wire real back-ends. Google is created only when asked for (needs a key)."""
    return TranslationPipeline(
        glossary=build_glossary(glossary_csv),
        memory=EmptyTranslationMemoryRepository(),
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
    )
