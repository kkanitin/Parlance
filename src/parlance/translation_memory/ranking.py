"""Re-ranking shared by every translation memory repository.

Vector search finds candidates; the final score blends that cosine similarity
with a rapidfuzz character-level ratio on text normalized by the source
`LanguageProfile`. The fuzzy part is what translators know as a "fuzzy match
percentage" and keeps an exact match on top even when an embedder is noisy.
"""

from collections.abc import Iterable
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


def rerank(
    text: str,
    candidates: Iterable[Candidate],
    profile: LanguageProfile,
    *,
    limit: int,
    min_score: float,
) -> list[TranslationMemoryMatch]:
    """Score, drop below ``min_score``, deduplicate, best first, at most ``limit``."""
    query = profile.normalize(text)
    best: dict[tuple[str, str], TranslationMemoryMatch] = {}
    for candidate in candidates:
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
