"""Sources that pair the two languages by sentence id: one file per language (PAR-112).

Google FLEURS publishes a ``<split>.tsv`` per language. Every row is one recording
of a FLoRes sentence: column 1 is the sentence id, which is the same in every
language, and column 3 the sentence as written. The publisher has done the
translation and the pairing; this module only joins the two files on the id, so
there is nothing to align and no numbering to read.

The sentences are independent (consecutive ids are unrelated topics), so a
document built from such a source has no document context: items get no
``context_before`` (see `has_document_context`).
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from parlance.corpus.alignment import AlignedSegment
from parlance.corpus.manifest import FormatName
from parlance.eval.speech_sample import read_fleurs_tsv

# A reader turns one language's file into {sentence id: text}.
SentenceReader = Callable[[Path], dict[str, str]]


def read_fleurs_text(path: Path) -> dict[str, str]:
    """FLEURS ``<split>.tsv`` -> {sentence id: raw transcript (the written sentence)}."""
    rows = read_fleurs_tsv(path.read_text(encoding="utf-8"))
    return {sentence_id: text for sentence_id, (_, text) in rows.items() if text}


SENTENCE_PAIR_FORMATS: dict[FormatName, SentenceReader] = {"fleurs": read_fleurs_text}


def has_document_context(format_name: FormatName) -> bool:
    """False when consecutive segments are unrelated sentences, not one running text."""
    return format_name not in SENTENCE_PAIR_FORMATS


@dataclass
class SentencePairAlignment:
    segments: list[AlignedSegment]
    unpaired: dict[str, list[str]] = field(default_factory=dict)  # lang -> ids only there


def _id_order(sentence_id: str) -> tuple[int, int | str]:
    return (0, int(sentence_id)) if sentence_id.isdigit() else (1, sentence_id)


def align_by_id(texts: dict[str, dict[str, str]]) -> SentencePairAlignment:
    """One segment per id present in both languages, in id order; unit ``s<id>``."""
    if len(texts) != 2:
        raise ValueError(f"need two languages, got {sorted(texts)}")
    shared = set.intersection(*(set(by_id) for by_id in texts.values()))
    segments = [
        AlignedSegment(
            f"s{sentence_id}", {lang: by_id[sentence_id] for lang, by_id in texts.items()}
        )
        for sentence_id in sorted(shared, key=_id_order)
    ]
    unpaired = {lang: sorted(set(by_id) - shared, key=_id_order) for lang, by_id in texts.items()}
    return SentencePairAlignment(segments, {k: v for k, v in unpaired.items() if v})
