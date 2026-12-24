"""Speed and cost of two runs side by side, for `eval-compare` (PAR-229).

Per direction, B minus A on the run-level numbers of `speed.json` (`eval/speed.py`):
latency per segment (p50 and p95, end to end and model time), model calls per segment
and translation cost per 1,000 segments. A rise of more than `GUARDRAIL_PERCENT` in a
latency or cost measure is called out: the PAR-198 guardrail asks for it to be reported
together with the quality it bought, which `eval-compare` shows above.

These are run-level numbers with no significance test: latency moves with the network,
the provider's load and rate limits, which a resample of items cannot capture. Two runs
measured at another concurrency or on another machine are flagged, not refused.
"""

from collections.abc import Sequence

from pydantic import BaseModel

from parlance.eval.speed import SpeedReport, SpeedRow

GUARDRAIL_PERCENT = 25.0


class SpeedMeasure(BaseModel):
    """One measure compared."""

    name: str
    guarded: bool  # a latency or cost measure the guardrail watches


MEASURES: tuple[SpeedMeasure, ...] = (
    SpeedMeasure(name="segment_ms_p50", guarded=True),
    SpeedMeasure(name="segment_ms_p95", guarded=True),
    SpeedMeasure(name="model_ms_per_segment_p50", guarded=True),
    SpeedMeasure(name="model_ms_per_segment_p95", guarded=True),
    SpeedMeasure(name="model_calls_per_segment", guarded=False),
    SpeedMeasure(name="cost_usd_per_1k_segments", guarded=True),
)


class SpeedComparison(BaseModel):
    """One measure in one direction: B minus A."""

    pair: str
    measure: str
    a: float | None
    b: float | None
    delta: float | None
    change_percent: float | None  # None when A is 0 or either is missing
    over_guardrail: bool  # a guarded measure rose more than GUARDRAIL_PERCENT


def _rows(report: SpeedReport | None, variant: str) -> dict[str, SpeedRow]:
    if report is None:
        return {}
    return {row.pair: row for row in report.rows if row.variant == variant}


def compare_speed(
    a: SpeedReport | None,
    variant_a: str,
    b: SpeedReport | None,
    variant_b: str,
    guardrail: float = GUARDRAIL_PERCENT,
) -> list[SpeedComparison]:
    """B minus A per direction and measure; a run without speed gives "–" values."""
    rows_a, rows_b = _rows(a, variant_a), _rows(b, variant_b)
    comparisons = []
    for pair in sorted(set(rows_a) | set(rows_b)):
        row_a, row_b = rows_a.get(pair), rows_b.get(pair)
        for measure in MEASURES:
            value_a = getattr(row_a, measure.name) if row_a else None
            value_b = getattr(row_b, measure.name) if row_b else None
            delta = None if value_a is None or value_b is None else value_b - value_a
            change = None if delta is None or not value_a else 100 * delta / value_a
            comparisons.append(
                SpeedComparison(
                    pair=pair,
                    measure=measure.name,
                    a=value_a,
                    b=value_b,
                    delta=delta,
                    change_percent=change,
                    over_guardrail=measure.guarded and change is not None and change > guardrail,
                )
            )
    return comparisons


def conditions_differ(a: SpeedReport | None, b: SpeedReport | None) -> list[str]:
    """What differs in how the two runs were measured: concurrency, machine."""
    if a is None or b is None:
        return []
    notes = []
    if a.concurrency != b.concurrency:
        notes.append(f"concurrency {a.concurrency} vs {b.concurrency}")
    if (a.machine or {}) != (b.machine or {}):
        notes.append("another machine")
    return notes


def _value(value: float | None) -> str:
    if value is None:
        return "–"
    return f"{value:,.0f}" if abs(value) >= 100 else f"{value:.3g}"


def _signed(value: float | None) -> str:
    if value is None:
        return "–"
    return f"{value:+,.0f}" if abs(value) >= 100 else f"{value:+.3g}"


def render_speed_comparison(
    comparisons: Sequence[SpeedComparison],
    a: SpeedReport | None,
    b: SpeedReport | None,
    guardrail: float = GUARDRAIL_PERCENT,
) -> list[str]:
    """Markdown lines: one speed table per direction, then the guardrail call-outs."""
    lines = ["", "## Speed and cost", ""]
    if a is None or b is None:
        missing = [name for name, run in (("A", a), ("B", b)) if run is None]
        lines += [
            f"{' and '.join(missing)} {'has' if len(missing) == 1 else 'have'} no speed.json "
            "(a run made before PAR-229): run "
            "`parlance eval-speed RUN` to build it from results.jsonl; its item and stage "
            "times then show as –."
        ]
    lines += [
        "Run-level numbers from speed.json, B minus A; no significance test (latency moves "
        "with the network and the provider's load). Segment ms is end to end, model ms the "
        f"draft, critique, refine and naturalize calls. **> +{guardrail:g}%** marks a latency "
        "or cost rise to report with the quality it bought (PAR-198)."
    ]
    shared = [name for name, run in (("A", a), ("B", b)) if run is not None and run.share_answers]
    if shared:
        lines += [
            "",
            f"> **No times for {' and '.join(shared)}:** made with `--share-answers`, where a "
            "shared answer takes no time. Cost and calls still compare.",
        ]
    differ = conditions_differ(a, b)
    if differ:
        lines += [
            "",
            "> **Measured differently** (" + "; ".join(differ) + "): the speed numbers do not "
            "compare. Cost and calls still do.",
        ]
    for pair in sorted({c.pair for c in comparisons}):
        lines += [
            "",
            f"### {pair}",
            "",
            "| Measure | A | B | Δ | Change | |",
            "|---|---|---|---|---|---|",
        ]
        for c in (c for c in comparisons if c.pair == pair):
            change = "–" if c.change_percent is None else f"{c.change_percent:+.0f}%"
            mark = f"**> +{guardrail:g}%**" if c.over_guardrail else ""
            lines.append(
                f"| {c.measure} | {_value(c.a)} | {_value(c.b)} | {_signed(c.delta)} "
                f"| {change} | {mark} |"
            )
    over = [c for c in comparisons if c.over_guardrail]
    if over:
        lines += [
            "",
            f"**Guardrail:** {len(over)} latency or cost measure(s) rose more than "
            f"{guardrail:g}%: "
            + ", ".join(f"{c.pair} {c.measure} {c.change_percent:+.0f}%" for c in over)
            + ". Report them with the quality change above.",
        ]
    return lines
