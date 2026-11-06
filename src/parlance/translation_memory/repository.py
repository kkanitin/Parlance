"""Translation memory: previously approved segment translations.

Weekend 1 ships only the interface and a stub that returns no matches, so
`full` mode currently adds register + document context but no memory examples.
The Postgres implementation will combine pgvector cosine search on embeddings
with rapidfuzz re-ranking (table ``translation_memory_segment``).
"""

from typing import Protocol

from parlance.models import LangPair, TranslationMemoryMatch


class TranslationMemoryRepository(Protocol):
    """Look up approved translations similar to a source segment."""

    def search(
        self, pair: LangPair, domain: str, text: str, limit: int
    ) -> list[TranslationMemoryMatch]:
        """Best matches first, at most ``limit``."""
        ...


class EmptyTranslationMemoryRepository:
    """Stub: no stored translations yet."""

    def search(
        self, pair: LangPair, domain: str, text: str, limit: int
    ) -> list[TranslationMemoryMatch]:
        return []
