"""Align a translation someone else made to its source, sentence by sentence (PAR-190).

A translation sent for scoring carries no ``[n]`` numbering, so its sentences are matched
to the source's here. Both texts are split the way the pipeline splits a source
(`PlainTextSource` -> `segmentation.segment`, each with its own profile), then aligned by dynamic
programming in the style of Gale & Church (1993):

- **Beads** 1:1, 1:0 (an omission candidate), 0:1, 2:1, 1:2, 2:2 and n:1 / 1:n up to 6.
  The long n:1 beads exist because Thai sentence splitting (crfcut) over-splits long
  legal clauses; a correct translation must not look like it dropped sentences.
- **Cost** = -log(prior of the bead) - log(P(length difference)), where the source length
  is scaled by the profiles' `relative_length` (as `output_check.expected_length`), plus a
  fact term: number, date and ID keys (`find_facts`) shared by both sides lower the cost,
  keys on one side only raise it. So facts anchor the alignment.
- **Paragraphs** are hard anchors when both texts have the same number of blank-line
  separated blocks; otherwise the whole text is aligned at once.
- A 0:1 bead (target text with no source) is merged into its neighbouring group, so every
  group has source sentences and no target text escapes the per-group checks.

Every source sentence ends up in exactly one group; a group with no target sentences is
an omission *candidate*. Lengths are flagged against `output_check`'s bounds: longer than
`MAX_LENGTH_RATIO` x expected + `LENGTH_SLACK` is "long", shorter than the mirror bound
(expected - slack) / ratio is "short". Language behaviour comes from the profiles only
(ADR 0004).
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from parlance.models import Segment
from parlance.output_check import LENGTH_SLACK, MAX_LENGTH_RATIO, expected_length
from parlance.profiles import LanguageProfile
from parlance.sources import segmentation
from parlance.sources.plain_text import PlainTextSource

LengthFlag = Literal["short", "long"]

# Prior probability of each bead (source sentences, target sentences). Gale & Church's
# priors for 1:1, 1:0/0:1, 2:1/1:2 and 2:2, plus small ones for the longer n:1 beads.
BEAD_PRIORS: dict[tuple[int, int], float] = {
    (1, 1): 0.89,
    (1, 0): 0.01,
    (0, 1): 0.01,
    (2, 1): 0.0445,
    (1, 2): 0.0445,
    (2, 2): 0.011,
    (3, 1): 0.01,
    (1, 3): 0.01,
    (4, 1): 0.004,
    (1, 4): 0.004,
    (5, 1): 0.002,
    (1, 5): 0.002,
    (6, 1): 0.002,
    (1, 6): 0.002,
}
# Variance of the target length per source character (Gale & Church's estimate).
LENGTH_VARIANCE = 6.8
# Cost per fact key found on one side of a bead only, and the reward per shared key.
FACT_MISMATCH_COST = 2.0
FACT_MATCH_REWARD = 1.0
OMITTED_FACT_COST = 1.0  # per fact key of a sentence aligned to nothing
# Only cells this far (in sentences) from the diagonal are searched; keeps long texts fast.
MIN_BAND = 12
BAND_SHARE = 0.15


@dataclass(frozen=True)
class AlignedGroup:
    """Source sentences and the translation sentences aligned to them."""

    source_indices: tuple[int, ...]
    target_indices: tuple[int, ...]
    expected_length: float  # characters the translation of these source sentences needs
    target_length: int
    length_flag: LengthFlag | None

    @property
    def omitted(self) -> bool:
        """No translation text was aligned to these source sentences."""
        return not self.target_indices


@dataclass(frozen=True)
class Alignment:
    """How the sentences of a translation line up with the sentences of its source."""

    source: list[Segment]
    target: list[Segment]
    groups: list[AlignedGroup]
    length_flag: LengthFlag | None  # the whole translation against the whole source
    # Per source block, when blocks were anchors (same number on both sides); else empty.
    block_flags: dict[int, LengthFlag | None]

    def group_of(self, source_index: int) -> int:
        """Index of the group holding source sentence ``source_index``."""
        for number, group in enumerate(self.groups):
            if source_index in group.source_indices:
                return number
        raise KeyError(source_index)


@dataclass(frozen=True)
class ScoringUnit:
    """One unit a scorecard scores: aligned groups of the translation and the reference.

    Usually one group; when the reference groups the source sentences differently, the
    smallest run of source sentences both alignments agree on (their common coarsening).
    """

    source_indices: tuple[int, ...]
    target_indices: tuple[int, ...]
    reference_indices: tuple[int, ...]
    groups: tuple[int, ...]  # indices into `Alignment.groups` of the translation


def scoring_units(translation: Alignment, reference: Alignment | None = None) -> list[ScoringUnit]:
    """Scoring units: the translation's groups, merged where the reference's groups overlap.

    Both alignments share the source sentences and every group is a contiguous run of
    them, so a unit closes where neither alignment has a group still open.
    """
    reference_groups = reference.groups if reference is not None else []
    units: list[ScoringUnit] = []
    source: list[int] = []
    target: list[int] = []
    refs: list[int] = []
    groups: list[int] = []
    reference_iter = iter(reference_groups)
    reference_end = -1
    for number, group in enumerate(translation.groups):
        source.extend(group.source_indices)
        target.extend(group.target_indices)
        groups.append(number)
        last = group.source_indices[-1]
        while reference_end < last:
            next_group = next(reference_iter, None)
            if next_group is None:
                break
            refs.extend(next_group.target_indices)
            reference_end = next_group.source_indices[-1]
        if reference is None or reference_end <= last:
            units.append(ScoringUnit(tuple(source), tuple(target), tuple(refs), tuple(groups)))
            source, target, refs, groups = [], [], [], []
    if source:
        units.append(ScoringUnit(tuple(source), tuple(target), tuple(refs), tuple(groups)))
    return units


def split(text: str, profile: LanguageProfile) -> list[Segment]:
    """Sentences of ``text`` as the pipeline splits a source (blank lines = blocks)."""
    return segmentation.segment(PlainTextSource(text).load(), profile)


def length_flag(
    source_length: int,
    target_length: int,
    source_profile: LanguageProfile,
    target_profile: LanguageProfile,
) -> LengthFlag | None:
    """ "long" or "short" when the translation length is outside `output_check`'s bounds."""
    expected = _expected(source_length, source_profile, target_profile)
    if target_length > MAX_LENGTH_RATIO * expected + LENGTH_SLACK:
        return "long"
    if target_length < (expected - LENGTH_SLACK) / MAX_LENGTH_RATIO:
        return "short"
    return None


def align(
    source_text: str,
    target_text: str,
    source_profile: LanguageProfile,
    target_profile: LanguageProfile,
) -> Alignment:
    """Split both texts and align their sentences."""
    return align_segments(
        split(source_text, source_profile),
        split(target_text, target_profile),
        source_profile,
        target_profile,
    )


def align_segments(
    source: list[Segment],
    target: list[Segment],
    source_profile: LanguageProfile,
    target_profile: LanguageProfile,
) -> Alignment:
    """Align already split sentences (see the module docstring)."""
    side = _Sides(source, target, source_profile, target_profile)
    source_blocks = _blocks(source)
    target_blocks = _blocks(target)
    anchored = len(source_blocks) == len(target_blocks) and len(source_blocks) > 1
    pairs = (
        list(zip(source_blocks, target_blocks, strict=True))
        if anchored
        else [([s.index for s in source], [t.index for t in target])]
    )
    beads: list[tuple[tuple[int, ...], tuple[int, ...]]] = []
    for source_indices, target_indices in pairs:
        beads.extend(_merge_orphans(side.align(source_indices, target_indices)))
    groups = [side.group(s, t) for s, t in beads]
    block_flags: dict[int, LengthFlag | None] = {}
    if anchored:
        for block, (source_indices, target_indices) in enumerate(pairs):
            block_flags[block] = length_flag(
                side.joined_length(source_indices, side.source, source_profile),
                side.joined_length(target_indices, side.target, target_profile),
                source_profile,
                target_profile,
            )
    document_flag = length_flag(
        side.joined_length([s.index for s in source], source, source_profile),
        side.joined_length([t.index for t in target], target, target_profile),
        source_profile,
        target_profile,
    )
    return Alignment(source, target, groups, document_flag, block_flags)


def _expected(
    source_length: int, source_profile: LanguageProfile, target_profile: LanguageProfile
) -> float:
    # `expected_length` takes a text; only its length matters.
    return expected_length(" " * source_length, source_profile, target_profile)


def _blocks(segments: Sequence[Segment]) -> list[list[int]]:
    blocks: dict[int, list[int]] = {}
    for segment in segments:
        blocks.setdefault(segment.block_index, []).append(segment.index)
    return list(blocks.values())


def _merge_orphans(
    beads: list[tuple[tuple[int, ...], tuple[int, ...]]],
) -> list[tuple[tuple[int, ...], tuple[int, ...]]]:
    """Attach 0:1 beads to the previous group (the next one at the start)."""
    merged: list[tuple[tuple[int, ...], tuple[int, ...]]] = []
    pending: tuple[int, ...] = ()
    for source_indices, target_indices in beads:
        if not source_indices:
            if merged:
                previous_source, previous_target = merged[-1]
                merged[-1] = (previous_source, previous_target + target_indices)
            else:
                pending += target_indices
            continue
        merged.append((source_indices, pending + target_indices))
        pending = ()
    if pending and merged:  # target text but no source sentence in this block at all
        merged[-1] = (merged[-1][0], merged[-1][1] + pending)
    return merged


class _Sides:
    """Both sides' lengths and fact keys, computed once per sentence."""

    def __init__(
        self,
        source: list[Segment],
        target: list[Segment],
        source_profile: LanguageProfile,
        target_profile: LanguageProfile,
    ) -> None:
        self.source = source
        self.target = target
        self._source_profile = source_profile
        self._target_profile = target_profile
        scale = target_profile.relative_length / source_profile.relative_length
        self._source_lengths = [len(s.text) * scale for s in source]
        self._target_lengths = [float(len(t.text)) for t in target]
        self._source_keys = [_keys(s.text, source_profile) for s in source]
        self._target_keys = [_keys(t.text, target_profile) for t in target]

    @staticmethod
    def joined_length(
        indices: Sequence[int], segments: Sequence[Segment], profile: LanguageProfile
    ) -> int:
        texts = [segments[i].text for i in indices]
        return len(profile.sentence_separator.join(texts))

    def group(
        self, source_indices: tuple[int, ...], target_indices: tuple[int, ...]
    ) -> AlignedGroup:
        source_length = self.joined_length(source_indices, self.source, self._source_profile)
        target_length = self.joined_length(target_indices, self.target, self._target_profile)
        return AlignedGroup(
            source_indices=source_indices,
            target_indices=target_indices,
            expected_length=_expected(source_length, self._source_profile, self._target_profile),
            target_length=target_length,
            length_flag=length_flag(
                source_length, target_length, self._source_profile, self._target_profile
            ),
        )

    def align(
        self, source_indices: list[int], target_indices: list[int]
    ) -> list[tuple[tuple[int, ...], tuple[int, ...]]]:
        """Minimum-cost bead sequence over these sentences (dynamic programming)."""
        n, m = len(source_indices), len(target_indices)
        if n == 0 or m == 0:
            return [((s,), ()) for s in source_indices] + (
                [((), tuple(target_indices))] if target_indices else []
            )
        band = max(MIN_BAND, math.ceil(BAND_SHARE * max(n, m)))
        infinity = math.inf
        cost = [[infinity] * (m + 1) for _ in range(n + 1)]
        back: list[list[tuple[int, int] | None]] = [[None] * (m + 1) for _ in range(n + 1)]
        cost[0][0] = 0.0
        for i in range(n + 1):
            centre = i * m / n
            low = max(0, math.floor(centre - band))
            high = min(m, math.ceil(centre + band))
            for j in range(low, high + 1):
                if i == 0 and j == 0:
                    continue
                best = infinity
                best_bead: tuple[int, int] | None = None
                for (di, dj), prior in BEAD_PRIORS.items():
                    if di > i or dj > j or cost[i - di][j - dj] == infinity:
                        continue
                    total = cost[i - di][j - dj] + self._bead_cost(
                        source_indices[i - di : i], target_indices[j - dj : j], prior
                    )
                    if total < best:
                        best, best_bead = total, (di, dj)
                cost[i][j] = best
                back[i][j] = best_bead
        beads: list[tuple[tuple[int, ...], tuple[int, ...]]] = []
        i, j = n, m
        while i > 0 or j > 0:
            step = back[i][j]
            if step is None:  # outside the band: should not happen with the diagonal
                raise RuntimeError("alignment found no path")
            di, dj = step
            beads.append((tuple(source_indices[i - di : i]), tuple(target_indices[j - dj : j])))
            i, j = i - di, j - dj
        beads.reverse()
        return beads

    def _bead_cost(self, sources: Sequence[int], targets: Sequence[int], prior: float) -> float:
        source_keys = frozenset().union(*(self._source_keys[i] for i in sources))
        target_keys = frozenset().union(*(self._target_keys[j] for j in targets))
        if not sources or not targets:
            # An omission or insertion has no length to compare: Gale & Church's length
            # term would make a dropped sentence costlier the longer it is, so the drop
            # would rather hide in a 2:1 bead than be found. Its lost facts cost half of
            # what a mismatch inside a bead does, for the same reason.
            lost = len(source_keys | target_keys)
            return -math.log(prior) + OMITTED_FACT_COST * lost
        facts = FACT_MISMATCH_COST * len(source_keys ^ target_keys) - FACT_MATCH_REWARD * len(
            source_keys & target_keys
        )
        source_length = sum(self._source_lengths[i] for i in sources)
        target_length = sum(self._target_lengths[j] for j in targets)
        mean = (source_length + target_length) / 2
        delta = abs(target_length - source_length) / math.sqrt(max(mean, 1.0) * LENGTH_VARIANCE)
        probability = max(math.erfc(delta / math.sqrt(2)), 1e-300)
        return -math.log(prior) - math.log(probability) + facts


def _keys(text: str, profile: LanguageProfile) -> frozenset[tuple[str, str]]:
    """Language-neutral keys of the hard facts in ``text`` (numbers, dates, IDs)."""
    keys: set[tuple[str, str]] = set()
    for fact in profile.find_facts(text):
        if fact.hard:
            keys.update(fact.keys)
    return frozenset(keys)
