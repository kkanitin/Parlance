"""Pipeline stages as small pure functions (each unit-testable on its own)."""

from collections.abc import Sequence

from parlance.glossary.matcher import GlossaryMatcher
from parlance.models import GlossaryTerm, LangPair, Segment, TranslationMemoryMatch
from parlance.profiles import LanguageProfile
from parlance.sources.base import Document
from parlance.translation_memory.repository import TranslationMemoryRepository

PARAGRAPH_SEPARATOR = "\n\n"


def segment(document: Document, profile: LanguageProfile) -> list[Segment]:
    """Split every block into sentences, remembering the block each came from."""
    segments: list[Segment] = []
    for block_index, block in enumerate(document.blocks):
        for sentence in profile.split_sentences(block.text):
            segments.append(
                Segment(
                    index=len(segments),
                    text=sentence,
                    block_index=block_index,
                    block_kind=block.kind,
                    block_path=block.path,
                )
            )
    return segments


def lookup_terms(
    segments: list[Segment], terms: list[GlossaryTerm], profile: LanguageProfile
) -> list[GlossaryTerm]:
    """Glossary terms that occur anywhere in the segments (first-occurrence order)."""
    matcher = GlossaryMatcher(terms, profile)
    found: dict[str, GlossaryTerm] = {}
    for seg in segments:
        for term in matcher.find_terms(seg.text):
            found.setdefault(term.term_id, term)
    return list(found.values())


def retrieve_memory(
    segments: list[Segment],
    repository: TranslationMemoryRepository,
    pair: LangPair,
    domain: str,
    limit: int,
    *,
    exclude: Sequence[str] = (),
) -> list[TranslationMemoryMatch]:
    """Best translation-memory matches across all segments, deduplicated."""
    best: dict[str, TranslationMemoryMatch] = {}
    for seg in segments:
        for match in repository.search(pair, domain, seg.text, limit, exclude=exclude):
            current = best.get(match.source_text)
            if current is None or match.score > current.score:
                best[match.source_text] = match
    return sorted(best.values(), key=lambda m: m.score, reverse=True)[:limit]


def assemble(segments: list[Segment], translations: list[str], target: LanguageProfile) -> str:
    """Rebuild text: sentences joined per block, blocks separated by blank lines."""
    blocks: dict[int, list[str]] = {}
    for seg, text in zip(segments, translations, strict=True):
        blocks.setdefault(seg.block_index, []).append(text.strip())
    return PARAGRAPH_SEPARATOR.join(
        target.sentence_separator.join(parts) for _, parts in sorted(blocks.items())
    )
