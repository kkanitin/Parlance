"""Propose glossary term pairs from aligned segment pairs (PAR-68).

A customer's approved translations (the translation memory file) already contain
their terminology. This module proposes (source term, target term) pairs from them
for a person to accept or reject; nothing here writes to a glossary. It is purely
statistical: no model call, no database, no new dependency, and the same input
gives the same output in the same order.

Algorithm, for one direction:

1. **Candidates per side.** Each text is normalized with its profile's
   ``normalize`` and tokenized with its ``tokenize``. Every run of 1 to
   ``max_tokens`` tokens that starts and ends on a word (a token with a letter that
   is not one of the profile's ``function_words``) and has no punctuation-only token
   is a candidate. Its text is the slice of the normalized text from the first
   token's start to the last token's end, so Thai stays unspaced and English keeps
   its spaces without a language branch here.
2. **Inflected forms are one candidate.** A candidate that the profile's
   ``term_pattern`` of a shorter candidate matches in full ("claims" for "claim")
   is folded into the shorter one, as the matcher would find both.
3. **Seen often enough.** Candidates found in fewer than ``min_count`` pairs are
   dropped.
4. **Fragments are dropped** on the source side: a candidate whose every
   occurrence lies inside one longer kept candidate ("sum" inside "sum insured") is
   not reported, like the matcher's longest-match rule.
5. **Pairing: Dice coefficient** over the sets of pairs a source and a target
   candidate occur in, ``2·|S∩T| / (|S|+|T|)``. Dice is bounded (0 to 1), needs no
   significance tables, and stays meaningful on the few hundred pairs a customer
   typically has, where log-likelihood scores are dominated by frequency; it also
   prefers the target whose occurrences match the source term's exactly over a
   fragment or an extension of it. Links are made by **competitive linking**: the
   strongest (source, target) link first, each term used once, at least
   ``min_count`` shared pairs; ties go to the longer term. Targets that explain the
   pairs the linked one does not are its alternatives (inconsistent customer usage,
   or a variant the reviewer may list as forbidden).
6. **Evidence is counted the way the pipeline matches:** ``source_count`` is the
   number of pairs whose normalized source the source term's ``term_pattern``
   finds, ``pair_count`` those whose normalized target the target term's pattern
   also finds (what `check_terms` would report once the term is accepted). Examples
   are taken from those pairs only.

Ranking is by ``score`` = dice² · log2(1 + pair_count) (`_rank_score`), then
``pair_count``, then the terms. Terms are written in
normalized form (casefolded), which is how the matcher compares them anyway.

Customer text is never logged: this module does not log at all.
"""

import bisect
import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from parlance.profiles import LanguageProfile

# A target becomes an alternative when it explains at least this many pairs the best
# target does not, with a Dice score of at least ALTERNATIVE_MIN_SCORE on those pairs.
ALTERNATIVE_MIN_PAIRS = 2
ALTERNATIVE_MIN_SCORE = 0.5

# Shorter candidates are list markers and stray letters ("c", "ค"), not terms.
MIN_TERM_LENGTH = 2

Span = tuple[int, int]


class ExtractionOptions(BaseModel, frozen=True):
    """Tuning knobs; the defaults are the ones measured in PAR-70."""

    min_count: int = Field(default=3, ge=1)  # pairs a term (and the term pair) must occur in
    max_tokens: int = Field(default=5, ge=1)  # longest candidate, in profile tokens
    max_examples: int = Field(default=3, ge=0)
    max_alternatives: int = Field(default=3, ge=0)


class Alternative(BaseModel, frozen=True):
    """Another target term seen for the same source term."""

    target_term: str
    pair_count: int  # pairs whose source has the source term and whose target has this one


class Example(BaseModel, frozen=True):
    """An input pair (as given) whose source has the source term and target the target term."""

    source_text: str
    target_text: str


class Candidate(BaseModel, frozen=True):
    """One proposed term pair and the evidence for it."""

    source_term: str  # normalized
    target_term: str  # normalized
    score: float  # ranking score: dice² · log2(1 + pair_count)
    dice: float  # association of the two terms' pair sets, 0 to 1
    source_count: int  # pairs whose source contains the source term
    pair_count: int  # ... and whose target contains the target term
    alternatives: list[Alternative] = Field(default_factory=list)
    examples: list[Example] = Field(default_factory=list)


@dataclass
class _Side:
    """N-gram occurrences on one side: candidate -> pair index -> spans."""

    texts: list[str]  # normalized, by pair index
    occurrences: dict[str, dict[int, list[Span]]] = field(default_factory=dict)

    def pairs(self, candidate: str) -> set[int]:
        return set(self.occurrences[candidate])


def _token_spans(profile: LanguageProfile, text: str) -> list[tuple[int, int, str]]:
    """Tokens of ``text`` with their offsets in it."""
    spans: list[tuple[int, int, str]] = []
    position = 0
    for token in profile.tokenize(text):
        start = text.find(token, position)
        if start < 0:  # the tokenizer changed the text; keep the part that lines up
            break
        spans.append((start, start + len(token), token))
        position = start + len(token)
    return spans


def _is_word(token: str) -> bool:
    return any(char.isalpha() for char in token)


def _collect(profile: LanguageProfile, texts: Sequence[str], options: ExtractionOptions) -> _Side:
    normalized = [profile.normalize(text) for text in texts]
    side = _Side(texts=normalized)
    function_words = profile.function_words()
    for index, text in enumerate(normalized):
        tokens = _token_spans(profile, text)
        edges = [_is_word(t) and t not in function_words for _, _, t in tokens]
        for first, (start, _, _) in enumerate(tokens):
            if not edges[first]:
                continue
            for last in range(first, min(first + options.max_tokens, len(tokens))):
                if not any(char.isalnum() for char in tokens[last][2]):
                    break  # never across punctuation
                if edges[last] and tokens[last][1] - start >= MIN_TERM_LENGTH:
                    end = tokens[last][1]
                    by_pair = side.occurrences.setdefault(text[start:end], {})
                    by_pair.setdefault(index, []).append((start, end))
    return side


def _fold_inflections(side: _Side, profile: LanguageProfile) -> None:
    """Fold a candidate into a shorter one whose ``term_pattern`` matches it in full.

    Only candidates that start with the shorter one minus its last character are
    compared (claim/claims, policy/policies), so this stays near-linear.
    """
    keys = sorted(side.occurrences)
    absorbed: set[str] = set()
    for short in sorted(keys, key=lambda key: (len(key), key)):
        if short in absorbed or len(short) < 2:
            continue
        stem = short[:-1]
        pattern = profile.term_pattern(short)
        at = bisect.bisect_left(keys, stem)
        while at < len(keys) and keys[at].startswith(stem):
            longer = keys[at]
            at += 1
            if len(longer) <= len(short) or longer in absorbed:
                continue
            if pattern.fullmatch(longer):
                target = side.occurrences[short]
                for pair, spans in side.occurrences.pop(longer).items():
                    target.setdefault(pair, []).extend(spans)
                absorbed.add(longer)


def _filter_min_count(side: _Side, min_count: int) -> None:
    side.occurrences = {
        key: by_pair for key, by_pair in side.occurrences.items() if len(by_pair) >= min_count
    }


def _drop_fragments(side: _Side) -> None:
    """Drop a candidate whose every occurrence lies inside one longer kept candidate.

    Then both occur in exactly the same pairs, so only candidates with the same pair
    set are compared ("sum" inside "sum insured"). A term that also occurs on its own
    once is kept: the reviewer decides.
    """
    by_pairs: dict[frozenset[int], list[str]] = {}
    for key in sorted(side.occurrences, key=lambda key: (-len(key), key)):
        by_pairs.setdefault(frozenset(side.occurrences[key]), []).append(key)

    def total(key: str) -> int:
        return sum(len(spans) for spans in side.occurrences[key].values())

    dropped: set[str] = set()
    for group in by_pairs.values():
        kept: list[str] = []
        for key in group:  # longest first
            count = total(key)
            if any(key in longer and count <= total(longer) * longer.count(key) for longer in kept):
                dropped.add(key)
            else:
                kept.append(key)
    side.occurrences = {k: v for k, v in side.occurrences.items() if k not in dropped}


def _dice(both: int, first: int, second: int) -> float:
    return 2 * both / (first + second)


def _overlapping(first: str, second: str) -> bool:
    return first in second or second in first


@dataclass(frozen=True)
class _Pairing:
    source: str
    target: str
    score: float
    alternatives: tuple[str, ...]


def _alternatives(
    rest: set[int],
    shared: Counter[str],
    target_pairs: dict[str, set[int]],
    best: str,
    limit: int,
) -> tuple[str, ...]:
    """Targets that explain the source term's pairs the best target does not."""
    chosen: list[str] = []
    while rest and len(chosen) < limit:
        ranked = sorted(
            (-_dice(len(target_pairs[term] & rest), len(rest), len(target_pairs[term])), term)
            for term in shared
            if len(target_pairs[term] & rest) >= ALTERNATIVE_MIN_PAIRS
            and not any(_overlapping(term, other) for other in (best, *chosen))
        )
        if not ranked or -ranked[0][0] < ALTERNATIVE_MIN_SCORE:
            break
        chosen.append(ranked[0][1])
        rest = rest - target_pairs[ranked[0][1]]
    return tuple(chosen)


def _pair(source: _Side, target: _Side, options: ExtractionOptions) -> list[_Pairing]:
    """Competitive linking: the strongest (source, target) links first, each term used once.

    Without it, every phrase around a term ("fine not exceeding", "liable to a fine")
    would be paired with the same target and crowd the list. Ties go to the longer
    target, then the longer source: when a fragment and the whole term occur in the
    same pairs, the whole term is the one a glossary wants (นักคณิตศาสตร์ประกันภัย,
    not นัก).
    """
    targets_in: dict[int, list[str]] = {}
    for key in sorted(target.occurrences):
        for pair in target.occurrences[key]:
            targets_in.setdefault(pair, []).append(key)
    target_pairs = {key: target.pairs(key) for key in target.occurrences}

    shared_by_source: dict[str, Counter[str]] = {}
    links: list[tuple[float, int, int, int, str, str]] = []
    for key in sorted(source.occurrences):
        pairs = source.pairs(key)
        shared: Counter[str] = Counter()
        for pair in pairs:
            shared.update(targets_in.get(pair, []))
        shared_by_source[key] = shared
        for term, count in shared.items():
            if count >= options.min_count:
                dice = _dice(count, len(pairs), len(target_pairs[term]))
                links.append((-dice, -count, -len(term), -len(key), key, term))
    links.sort()

    pairings: list[_Pairing] = []
    linked_sources: set[str] = set()
    linked_targets: set[str] = set()
    for negative_dice, _, _, _, key, term in links:
        if key in linked_sources or term in linked_targets:
            continue
        linked_sources.add(key)
        linked_targets.add(term)
        rest = source.pairs(key) - target_pairs[term]
        alternatives = _alternatives(
            rest, shared_by_source[key], target_pairs, term, options.max_alternatives
        )
        pairings.append(_Pairing(key, term, -negative_dice, alternatives))
    return pairings


def _rank_score(dice: float, pair_count: int) -> float:
    """dice² · log2(1 + pair_count): association first, then evidence.

    Dice alone ranks a phrase seen together in 3 pairs (Dice 1) above a term seen
    in 30 (Dice 0.9); the log term rewards evidence, and squaring Dice keeps a pair
    that always co-occurs (1.0 in 7 pairs: 3.0) above a looser one (0.7 in 30: 2.4).
    """
    return dice * dice * math.log2(1 + pair_count)


def extract_candidates(
    pairs: Sequence[tuple[str, str]],
    source_profile: LanguageProfile,
    target_profile: LanguageProfile,
    options: ExtractionOptions | None = None,
) -> list[Candidate]:
    """Ranked candidate term pairs from aligned (source text, target text) pairs.

    ``pairs`` must all be in one direction (source language -> target language).
    """
    options = options or ExtractionOptions()
    source = _collect(source_profile, [s for s, _ in pairs], options)
    target = _collect(target_profile, [t for _, t in pairs], options)
    for side, profile in ((source, source_profile), (target, target_profile)):
        _fold_inflections(side, profile)
        _filter_min_count(side, options.min_count)
    _drop_fragments(source)

    candidates: list[Candidate] = []
    for pairing in _pair(source, target, options):
        source_pattern = source_profile.term_pattern(pairing.source)
        target_pattern = target_profile.term_pattern(pairing.target)
        with_source = [i for i, text in enumerate(source.texts) if source_pattern.search(text)]
        with_both = [i for i in with_source if target_pattern.search(target.texts[i])]
        if len(with_both) < options.min_count:
            continue
        alternatives = []
        for term in pairing.alternatives:
            pattern = target_profile.term_pattern(term)
            count = sum(1 for i in with_source if pattern.search(target.texts[i]))
            alternatives.append(Alternative(target_term=term, pair_count=count))
        candidates.append(
            Candidate(
                source_term=pairing.source,
                target_term=pairing.target,
                score=round(_rank_score(pairing.score, len(with_both)), 4),
                dice=round(pairing.score, 4),
                source_count=len(with_source),
                pair_count=len(with_both),
                alternatives=alternatives,
                examples=[
                    Example(source_text=pairs[i][0], target_text=pairs[i][1])
                    for i in with_both[: options.max_examples]
                ],
            )
        )
    return sorted(
        candidates,
        key=lambda c: (-c.score, -c.pair_count, c.source_term, c.target_term),
    )
