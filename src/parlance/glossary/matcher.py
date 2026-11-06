"""Find glossary terms in source text.

Matching runs on *normalized* text and never on tokens: a word tokenizer can
split a Thai compound differently from the glossary entry (e.g. newmm keeps
"ตามเงื่อนไข" as one token), which would hide the term "เงื่อนไข".

Algorithm:
1. Exact pass: each term's profile-specific pattern, longest terms first; a span
   already claimed by a longer term cannot be claimed again ("policyholder"
   beats "policy").
2. Fuzzy pass (rapidfuzz): terms not found exactly may still match a near-identical
   span (typos, missing hyphen) if the score clears ``fuzzy_threshold``.

Offsets refer to the normalized text.
"""

from rapidfuzz import fuzz

from parlance.models import GlossaryHit, GlossaryTerm
from parlance.profiles import LanguageProfile

DEFAULT_FUZZY_THRESHOLD = 92.0
# Short terms produce too many accidental fuzzy matches.
MIN_FUZZY_LENGTH = 6


def _overlaps(start: int, end: int, taken: list[tuple[int, int]]) -> bool:
    return any(start < t_end and t_start < end for t_start, t_end in taken)


def _best_fuzzy_span(term: str, text: str, slack: int = 2) -> tuple[float, int, int] | None:
    """Locate ``term`` approximately in ``text`` and return (score, start, end).

    ``partial_ratio_alignment`` compares fixed windows of len(term), so a word
    with a dropped letter is scored against a window that includes a neighbouring
    character. Re-scoring a few nearby span sizes with plain ``ratio`` fixes that.
    """
    alignment = fuzz.partial_ratio_alignment(term, text)
    if alignment is None:
        return None
    best = (alignment.score, alignment.dest_start, alignment.dest_end)
    for start in range(max(0, alignment.dest_start - slack), alignment.dest_start + slack + 1):
        for end in range(
            alignment.dest_end - slack, min(len(text), alignment.dest_end + slack) + 1
        ):
            if end - start < MIN_FUZZY_LENGTH:
                continue
            candidate = text[start:end]
            if candidate != candidate.strip():
                continue  # don't let a span start or end on whitespace
            score = fuzz.ratio(term, candidate)
            if score > best[0]:
                best = (score, start, end)
    return best


class GlossaryMatcher:
    """Matches one direction's terms against source-language text."""

    def __init__(
        self,
        terms: list[GlossaryTerm],
        source_profile: LanguageProfile,
        fuzzy_threshold: float | None = DEFAULT_FUZZY_THRESHOLD,
    ) -> None:
        self._profile = source_profile
        self._fuzzy_threshold = fuzzy_threshold
        normalized = [(source_profile.normalize(t.source_term), t) for t in terms]
        # Longest first so longer terms claim their spans before shorter ones.
        self._terms = sorted(normalized, key=lambda pair: len(pair[0]), reverse=True)

    def find(self, text: str) -> list[GlossaryHit]:
        """All non-overlapping term occurrences, ordered by position."""
        normalized = self._profile.normalize(text)
        taken: list[tuple[int, int]] = []
        hits: list[GlossaryHit] = []
        unmatched: list[tuple[str, GlossaryTerm]] = []

        for norm_term, term in self._terms:
            found = False
            for match in self._profile.term_pattern(norm_term).finditer(normalized):
                if _overlaps(match.start(), match.end(), taken):
                    continue
                taken.append((match.start(), match.end()))
                hits.append(GlossaryHit(term=term, start=match.start(), end=match.end()))
                found = True
            if not found:
                unmatched.append((norm_term, term))

        if self._fuzzy_threshold is not None:
            for norm_term, term in unmatched:
                if len(norm_term) < MIN_FUZZY_LENGTH:
                    continue
                span = _best_fuzzy_span(norm_term, normalized)
                if span is None:
                    continue
                score, start, end = span
                if score < self._fuzzy_threshold or _overlaps(start, end, taken):
                    continue
                taken.append((start, end))
                hits.append(GlossaryHit(term=term, start=start, end=end, fuzzy_score=score))

        return sorted(hits, key=lambda hit: hit.start)

    def find_terms(self, text: str) -> list[GlossaryTerm]:
        """Distinct terms present in ``text``, in order of first occurrence."""
        seen: dict[str, GlossaryTerm] = {}
        for hit in self.find(text):
            seen.setdefault(hit.term.term_id, hit.term)
        return list(seen.values())
