"""How well the needs-review flag finds bad translations (PAR-67).

The unit is the **eval item**, because the reference is per item: an item is flagged
when any of its segments needs review (`parlance.quality.confidence.assess`), and its
confidence is the lowest of its segments.

An item is **bad** when, against its reference:

- its sentence chrF is below ``bad_chrf_below`` (default `BAD_CHRF_BELOW`), or
- a labelled expected term is missing or replaced by a forbidden variant.

The two causes are reported apart. The term cause overlaps with a hard rule of the
flag (a missed glossary term always flags), so its recall is high by construction;
the chrF cause is independent of the flag's inputs and is the harder test.

Decisions are re-made from the stored segment signals, so any threshold can be
evaluated after the run, with or without the quality estimate, without a model call.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from pydantic import BaseModel

from parlance.eval.runner import ItemResult
from parlance.fact_check import FactReport
from parlance.models import SegmentSignals
from parlance.quality.confidence import assess
from parlance.translation_metrics import chrf

BAD_CHRF_BELOW = 60.0
DEFAULT_THRESHOLDS = (0.5, 0.7, 0.8, 0.85, 0.9, 0.95)
ALL_PAIRS = "all"
DEFAULT_TARGET_RECALL = 0.8

SIGNALS = "signals"
SIGNALS_AND_QUALITY = "signals + quality estimate"


@dataclass(frozen=True)
class _Item:
    item_id: str
    mode: str
    pair: str
    bad_chrf: bool
    bad_term: bool
    signals: list[SegmentSignals]
    warnings: list[str]
    document_missed: list[str]
    document_facts: FactReport | None

    @property
    def bad(self) -> bool:
        return self.bad_chrf or self.bad_term


class FlagRow(BaseModel):
    """Flag rate and bad items caught at one threshold, for one mode and configuration."""

    mode: str
    pair: str  # a language pair such as "en->th", or ALL_PAIRS
    config: str  # SIGNALS or SIGNALS_AND_QUALITY
    threshold: float
    items: int
    flagged: int
    bad: int
    caught: int  # bad items that were flagged
    bad_chrf: int
    caught_chrf: int
    bad_term: int
    caught_term: int

    @property
    def flag_rate(self) -> float | None:
        return self.flagged / self.items if self.items else None

    @property
    def recall(self) -> float | None:
        return self.caught / self.bad if self.bad else None

    @property
    def recall_chrf(self) -> float | None:
        return self.caught_chrf / self.bad_chrf if self.bad_chrf else None

    @property
    def recall_term(self) -> float | None:
        return self.caught_term / self.bad_term if self.bad_term else None

    @property
    def missed_share(self) -> float | None:
        """Share of unflagged items that are bad: what slips through to publication."""
        unflagged = self.items - self.flagged
        return (self.bad - self.caught) / unflagged if unflagged else None


class HeldOutRow(BaseModel):
    """A threshold chosen on tuning items, then measured on the other items."""

    mode: str
    config: str
    target_recall: float
    threshold: float | None  # None: no threshold reached the target on the tuning items
    tune: FlagRow | None
    test: FlagRow | None


def _items(results: Iterable[ItemResult], bad_chrf_below: float) -> list[_Item]:
    items: list[_Item] = []
    for r in results:
        if r.result is None or r.hypothesis is None or not r.result.segment_signals:
            continue  # errored, or written before segment signals existed
        expected = r.expected_terms
        items.append(
            _Item(
                item_id=r.item_id,
                mode=r.mode,
                pair=r.pair,
                bad_chrf=chrf([r.hypothesis], [r.reference]) < bad_chrf_below,
                bad_term=bool(expected.missed or expected.forbidden_used),
                signals=r.result.segment_signals,
                warnings=r.result.warnings,
                document_missed=r.result.terms.missed,
                document_facts=r.result.facts,
            )
        )
    return items


def _flagged(item: _Item, threshold: float, use_quality: bool) -> bool:
    for signal in item.signals:
        judged = (
            signal
            if use_quality
            else signal.model_copy(update={"quality_score": None, "quality_reason": None})
        )
        decision = assess(
            judged, item.warnings, threshold, item.document_missed, item.document_facts
        )
        if decision.needs_review:
            return True
    return False


def _configs(items: Sequence[_Item]) -> list[str]:
    has_quality = any(s.quality_score is not None for i in items for s in i.signals)
    return [SIGNALS, SIGNALS_AND_QUALITY] if has_quality else [SIGNALS]


def _row(
    items: Sequence[_Item], mode: str, config: str, threshold: float, pair: str = ALL_PAIRS
) -> FlagRow:
    flags = [_flagged(i, threshold, config == SIGNALS_AND_QUALITY) for i in items]
    return FlagRow(
        mode=mode,
        pair=pair,
        config=config,
        threshold=threshold,
        items=len(items),
        flagged=sum(flags),
        bad=sum(i.bad for i in items),
        caught=sum(f and i.bad for i, f in zip(items, flags, strict=True)),
        bad_chrf=sum(i.bad_chrf for i in items),
        caught_chrf=sum(f and i.bad_chrf for i, f in zip(items, flags, strict=True)),
        bad_term=sum(i.bad_term for i in items),
        caught_term=sum(f and i.bad_term for i, f in zip(items, flags, strict=True)),
    )


def _by_mode(items: Sequence[_Item]) -> dict[str, list[_Item]]:
    modes: dict[str, list[_Item]] = {}
    for item in items:
        modes.setdefault(item.mode, []).append(item)
    return modes


def flagging_rows(
    results: Iterable[ItemResult],
    thresholds: Sequence[float] = DEFAULT_THRESHOLDS,
    bad_chrf_below: float = BAD_CHRF_BELOW,
) -> list[FlagRow]:
    """One row per mode x configuration x language pair (each pair, then all) x threshold.

    The quality-estimate configuration appears only when the run has estimates.
    """
    rows: list[FlagRow] = []
    for mode, items in _by_mode(_items(results, bad_chrf_below)).items():
        pairs = sorted({i.pair for i in items})
        groups = [(pair, [i for i in items if i.pair == pair]) for pair in pairs]
        if len(pairs) > 1:
            groups.append((ALL_PAIRS, items))
        for config in _configs(items):
            for pair, group in groups:
                rows += [_row(group, mode, config, t, pair) for t in thresholds]
    return rows


class QualityCoverage(BaseModel):
    """How many translated segments of a mode got a quality estimate."""

    mode: str
    scored: int
    segments: int  # segments with their own translation (only those are sent to the judge)


def quality_coverage(
    results: Iterable[ItemResult], bad_chrf_below: float = BAD_CHRF_BELOW
) -> list[QualityCoverage]:
    """Per mode with any estimate: an unscored segment counts as "no signal" and is
    flagged, so a judge that failed often inflates the flag rate."""
    out: list[QualityCoverage] = []
    for mode, items in _by_mode(_items(results, bad_chrf_below)).items():
        translated = [s for i in items for s in i.signals if s.translation is not None]
        scored = sum(s.quality_score is not None for s in translated)
        if scored:
            out.append(QualityCoverage(mode=mode, scored=scored, segments=len(translated)))
    return out


def held_out_rows(
    results: Iterable[ItemResult],
    tune_ids: set[str],
    thresholds: Sequence[float] = DEFAULT_THRESHOLDS,
    bad_chrf_below: float = BAD_CHRF_BELOW,
    target_recall: float = DEFAULT_TARGET_RECALL,
) -> list[HeldOutRow]:
    """Pick, on the ``tune_ids`` items, the threshold with the lowest flag rate whose recall
    of bad items reaches ``target_recall``; report it on the remaining items."""
    out: list[HeldOutRow] = []
    for mode, items in _by_mode(_items(results, bad_chrf_below)).items():
        tune = [i for i in items if i.item_id in tune_ids]
        test = [i for i in items if i.item_id not in tune_ids]
        for config in _configs(items):
            candidates = [
                row
                for row in (_row(tune, mode, config, t) for t in thresholds)
                if row.recall is not None and row.recall >= target_recall
            ]
            chosen = min(candidates, key=lambda r: (r.flagged, r.threshold), default=None)
            out.append(
                HeldOutRow(
                    mode=mode,
                    config=config,
                    target_recall=target_recall,
                    threshold=None if chosen is None else chosen.threshold,
                    tune=chosen,
                    test=None
                    if chosen is None or not test
                    else _row(test, mode, config, chosen.threshold),
                )
            )
    return out


def _percent(value: float | None) -> str:
    return "–" if value is None else f"{value:.0%}"


def _count(caught: int, bad: int) -> str:
    return f"{caught}/{bad} ({_percent(caught / bad if bad else None)})"


FLAGGING_HEADER = [
    "Mode",
    "Pair",
    "Signals used",
    "Threshold",
    "Flagged",
    "Bad caught",
    "chrF-bad caught",
    "Term-bad caught",
    "Bad among unflagged",
]


def flagging_table_rows(rows: Sequence[FlagRow]) -> list[list[str]]:
    return [
        [
            row.mode,
            row.pair,
            row.config,
            f"{row.threshold:.2f}",
            f"{row.flagged}/{row.items} ({_percent(row.flag_rate)})",
            _count(row.caught, row.bad),
            _count(row.caught_chrf, row.bad_chrf),
            _count(row.caught_term, row.bad_term),
            _percent(row.missed_share),
        ]
        for row in rows
    ]


def definition_line(bad_chrf_below: float) -> str:
    return (
        "Unit: eval item (flagged if any of its segments needs review). Bad = sentence "
        f"chrF below {bad_chrf_below:g} against the reference (chrF-bad) or a labelled "
        "expected term missing or replaced by a forbidden variant (term-bad). A missed "
        "glossary term always flags, so term-bad recall is high by construction; chrF-bad "
        "is the independent test. Bad among unflagged = share of the items a reviewer "
        "would skip that are bad."
    )


def render_flagging(
    rows: Sequence[FlagRow],
    bad_chrf_below: float = BAD_CHRF_BELOW,
    held_out: Sequence[HeldOutRow] = (),
    coverage: Sequence[QualityCoverage] = (),
) -> list[str]:
    """The summary.md section; empty when the run has no segment signals."""
    if not rows:
        return []
    lines = [
        "",
        "## Needs-review flagging",
        "",
        "| " + " | ".join(FLAGGING_HEADER) + " |",
        "|" + "---|" * len(FLAGGING_HEADER),
        *("| " + " | ".join(cells) + " |" for cells in flagging_table_rows(rows)),
        "",
        definition_line(bad_chrf_below),
    ]
    for c in coverage:
        lines += [
            "",
            f"Quality estimate present for {c.scored} of {c.segments} translated segments "
            f"in `{c.mode}`; a segment without one counts as having no signal.",
        ]
    if held_out:
        lines += [
            "",
            "### Threshold chosen on tuning items, measured on the rest",
            "",
            "| Mode | Signals used | Target recall | Threshold | Tuning: flagged, bad caught "
            "| Held out: flagged | Held out: bad caught | Held out: chrF-bad caught "
            "| Held out: bad among unflagged |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        for h in held_out:
            if h.threshold is None or h.tune is None:
                lines.append(
                    f"| {h.mode} | {h.config} | {h.target_recall:.0%} | none reached it "
                    "| – | – | – | – | – |"
                )
                continue
            test = h.test
            lines.append(
                f"| {h.mode} | {h.config} | {h.target_recall:.0%} | {h.threshold:.2f} "
                f"| {_percent(h.tune.flag_rate)}, {_percent(h.tune.recall)} "
                + (
                    f"| {test.flagged}/{test.items} ({_percent(test.flag_rate)}) "
                    f"| {_count(test.caught, test.bad)} "
                    f"| {_count(test.caught_chrf, test.bad_chrf)} "
                    f"| {_percent(test.missed_share)} |"
                    if test is not None
                    else "| – | – | – | – |"
                )
            )
    return lines
