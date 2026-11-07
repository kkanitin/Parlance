"""Re-ranking shared by every translation memory repository.

Vector search finds candidates; the final score blends that cosine similarity
with a rapidfuzz character-level ratio on text normalized by the source
`LanguageProfile`. The fuzzy part is what translators know as a "fuzzy match
percentage" and keeps an exact match on top even when an embedder is noisy.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from rapidfuzz import fuzz

from parlance.models import TranslationMemoryMatch
from parlance.profiles import LanguageProfile

FUZZY_WEIGHT = 0.5  # share of the final score taken by the rapidfuzz ratio
DEFAULT_MIN_SCORE = 0.5
DEFAULT_CANDIDATES = 20  # how many nearest neighbours to re-rank per query


@dataclass(frozen=True)
class Candidate:
    """A stored translation returned by vector search."""

    source_text: str
    target_text: str
    cosine: float  # -1..1 from the embedder; 1 = same direction


class Exclusion:
    """Leakage guard: rejects candidates whose text occurs inside an excluded text.

    The source side is compared in the source profile's normalization and the
    target side in the target profile's, so the item's own source (as a stored
    source text) and its own reference (as a stored target text) are both caught,
    including single sentences of a multi-sentence item.
    """

    def __init__(
        self, texts: Sequence[str], source: LanguageProfile, target: LanguageProfile
    ) -> None:
        self._source, self._target = source, target
        self._source_texts = [source.normalize(t) for t in texts if t.strip()]
        self._target_texts = [target.normalize(t) for t in texts if t.strip()]

    def rejects(self, candidate: Candidate) -> bool:
        source = self._source.normalize(candidate.source_text)
        target = self._target.normalize(candidate.target_text)
        return any(source in t for t in self._source_texts) or any(
            target in t for t in self._target_texts
        )


def rerank(
    text: str,
    candidates: Iterable[Candidate],
    profile: LanguageProfile,
    *,
    limit: int,
    min_score: float,
    exclusion: Exclusion | None = None,
) -> list[TranslationMemoryMatch]:
    """Drop excluded, score, drop below ``min_score``, deduplicate, best first, ``limit``."""
    query = profile.normalize(text)
    best: dict[tuple[str, str], TranslationMemoryMatch] = {}
    for candidate in candidates:
        if exclusion is not None and exclusion.rejects(candidate):
            continue
        fuzzy = fuzz.ratio(query, profile.normalize(candidate.source_text)) / 100
        cosine = min(max(candidate.cosine, 0.0), 1.0)
        score = round((1 - FUZZY_WEIGHT) * cosine + FUZZY_WEIGHT * fuzzy, 4)
        if score < min_score:
            continue
        key = (candidate.source_text, candidate.target_text)
        if key not in best or score > best[key].score:
            best[key] = TranslationMemoryMatch(
                source_text=candidate.source_text, target_text=candidate.target_text, score=score
            )
    ranked = sorted(best.values(), key=lambda m: (-m.score, m.source_text))
    return ranked[:limit]
