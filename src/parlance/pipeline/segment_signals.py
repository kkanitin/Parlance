"""Per-segment risk signals (PAR-64): why one segment of a translation might be wrong.

Everything here comes from what the pipeline already has (the post-check, translation
memory search, output parsing, the source's own warnings); no extra model call. The
document-level result (`TranslationResult.terms`, `.memory`, `.warnings`) is unchanged;
these signals sit next to it.
"""

from collections.abc import Sequence

from parlance.fact_check import check_facts
from parlance.glossary.term_checker import check_terms
from parlance.models import GlossaryTerm, Segment, SegmentSignals, TranslationMemoryMatch
from parlance.profiles import LanguageProfile
from parlance.sources.audio import WARNING_KEY
from parlance.sources.base import Document

# Prefix of a segment warning carried over from the source (speech-to-text distrusted it).
TRANSCRIPTION_WARNING_PREFIX = "transcription: "


def build_segment_signals(
    segments: Sequence[Segment],
    *,
    translations: Sequence[str] | None,
    terms_by_segment: Sequence[Sequence[GlossaryTerm]],
    memory_by_segment: Sequence[Sequence[TranslationMemoryMatch]] | None,
    source: LanguageProfile,
    target: LanguageProfile,
    glossary: Sequence[GlossaryTerm],
    document: Document | None = None,
    alignment_warning: str | None = None,
) -> list[SegmentSignals]:
    """One `SegmentSignals` per segment.

    ``translations`` is None when the output could not be split per segment; then every
    segment gets ``alignment_warning`` and no per-segment term check runs (a term check
    on the whole output would credit one segment with another's translation).
    ``memory_by_segment`` is None when the memory feature is off. ``glossary`` is the
    direction's whole glossary, as for the document-level post-check.
    """
    signals: list[SegmentSignals] = []
    for position, segment in enumerate(segments):
        translation = None if translations is None else translations[position].strip()
        warnings: list[str] = []
        if translations is None and alignment_warning:
            warnings.append(alignment_warning)
        if document is not None and segment.block_index < len(document.blocks):
            transcription = document.blocks[segment.block_index].metadata.get(WARNING_KEY)
            if transcription:
                warnings.append(TRANSCRIPTION_WARNING_PREFIX + transcription)
        matches = None if memory_by_segment is None else memory_by_segment[position]
        signals.append(
            SegmentSignals(
                index=segment.index,
                source=segment.text,
                translation=translation,
                terms=(
                    None
                    if translation is None
                    else check_terms(
                        list(terms_by_segment[position]), translation, target, glossary=glossary
                    )
                ),
                facts=(
                    None
                    if translation is None
                    else check_facts(segment.text, translation, source, target)
                ),
                memory_best_score=(
                    # 0.0: memory was searched and nothing passed its minimum score
                    None if matches is None else max((m.score for m in matches), default=0.0)
                ),
                memory_matches=None if matches is None else len(matches),
                warnings=warnings,
            )
        )
    return signals
