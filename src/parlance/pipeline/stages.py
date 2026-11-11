"""Pipeline stages as small pure functions (each unit-testable on its own)."""

from collections.abc import Sequence
from dataclasses import dataclass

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


def lookup_terms_by_segment(
    segments: list[Segment], terms: list[GlossaryTerm], profile: LanguageProfile
) -> list[list[GlossaryTerm]]:
    """Glossary terms found in each segment (each term once per segment, in match order)."""
    matcher = GlossaryMatcher(terms, profile)
    per_segment: list[list[GlossaryTerm]] = []
    for seg in segments:
        found: dict[str, GlossaryTerm] = {}
        for term in matcher.find_terms(seg.text):
            found.setdefault(term.term_id, term)
        per_segment.append(list(found.values()))
    return per_segment


def merge_terms(per_segment: list[list[GlossaryTerm]]) -> list[GlossaryTerm]:
    """The document's terms: every segment's terms, first occurrence wins."""
    found: dict[str, GlossaryTerm] = {}
    for terms in per_segment:
        for term in terms:
            found.setdefault(term.term_id, term)
    return list(found.values())


def lookup_terms(
    segments: list[Segment], terms: list[GlossaryTerm], profile: LanguageProfile
) -> list[GlossaryTerm]:
    """Glossary terms that occur anywhere in the segments (first-occurrence order)."""
    return merge_terms(lookup_terms_by_segment(segments, terms, profile))


@dataclass(frozen=True)
class MemoryRetrieval:
    """Translation memory found for a request."""

    examples: list[TranslationMemoryMatch]  # deduplicated top-`limit`: what the prompt gets
    per_segment: list[list[TranslationMemoryMatch]]  # each segment's own matches, best first


def retrieve_memory_detailed(
    segments: list[Segment],
    repository: TranslationMemoryRepository,
    pair: LangPair,
    domain: str | None,
    limit: int,
    *,
    exclude: Sequence[str] = (),
) -> MemoryRetrieval:
    """Search memory once per segment; keep each segment's matches and the prompt's examples.

    With no domain (``None``) nothing is searched: memory entries always have a domain.
    """
    per_segment = [
        [] if domain is None else repository.search(pair, domain, seg.text, limit, exclude=exclude)
        for seg in segments
    ]
    best: dict[str, TranslationMemoryMatch] = {}
    for matches in per_segment:
        for match in matches:
            current = best.get(match.source_text)
            if current is None or match.score > current.score:
                best[match.source_text] = match
    examples = sorted(best.values(), key=lambda m: m.score, reverse=True)[:limit]
    return MemoryRetrieval(examples=examples, per_segment=per_segment)


def retrieve_memory(
    segments: list[Segment],
    repository: TranslationMemoryRepository,
    pair: LangPair,
    domain: str | None,
    limit: int,
    *,
    exclude: Sequence[str] = (),
) -> list[TranslationMemoryMatch]:
    """Best translation-memory matches across all segments, deduplicated."""
    return retrieve_memory_detailed(
        segments, repository, pair, domain, limit, exclude=exclude
    ).examples


def assemble(segments: list[Segment], translations: list[str], target: LanguageProfile) -> str:
    """Rebuild text: sentences joined per block, blocks separated by blank lines."""
    blocks: dict[int, list[str]] = {}
    for seg, text in zip(segments, translations, strict=True):
        blocks.setdefault(seg.block_index, []).append(text.strip())
    return PARAGRAPH_SEPARATOR.join(
        target.sentence_separator.join(parts) for _, parts in sorted(blocks.items())
    )
