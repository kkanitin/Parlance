"""Summary rows and results tables of an eval run.

`summarize` turns item results into one `SummaryRow` per pair and mode; the `*_table`
functions turn those rows (and the paired comparisons) into `Table` cells. summary.md
(`report.py`) and the eval results page (`runs.py`) both show these same cells, so
there is one definition of every number they print.
"""

import itertools
import math
import statistics
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel

from parlance.eval.metrics import chrf, forbidden_count, term_accuracy
from parlance.eval.runner import ItemResult
from parlance.eval.significance import (
    Comparison,
    ComparisonRequest,
    MetricName,
    ScoreInterval,
)
from parlance.models import Mode
from parlance.pipeline.modes import (
    FEATURES,
    LEAVE_ONE_OUT_PREFIX,
    join_label,
    leave_one_out,
    split_label,
    with_domain_label,
)
from parlance.pipeline.output_check import EXTRA_TEXT_WARNINGS
from parlance.pipeline.runner import NUMBERING_WARNING

DIFFERENCE_TABLE = "difference"

CONTRIBUTION_TABLE = "contribution"

MODEL_TABLE = "model"

DOMAIN_TABLE = "domain"

ComparisonKey = tuple[str, str, str, str, MetricName]  # table, pair, mode, baseline, metric


class SummaryRow(BaseModel):
    """Aggregated metrics for one (language pair, mode)."""

    pair: str
    mode: str
    n: int
    errors: int
    chrf: float | None
    term_accuracy: float | None
    forbidden: int
    memory_hit_rate: float | None  # share of items with >= 1 memory example; None if mode has no TM
    comet: float | None
    avg_latency_ms: float | None
    cost_usd: float | None
    # Mean cost per successful item x 1,000, over the items that have a cost.
    cost_per_1k_items: float | None = None
    # Where the costs come from: "provider", "configured", "not priced" or a mix
    # ("configured+provider"); None when nothing succeeded.
    pricing: str | None = None
    # Successful LLM translations whose `[n]` numbering broke (output kept unaligned);
    # None when the mode makes no LLM call.
    numbering_failures: int | None = None
    numbering_failure_rate: float | None = None
    # Successful translations flagged as too long or with markdown the source lacks
    # (`EXTRA_TEXT_WARNINGS`); None when nothing succeeded.
    extra_text: int | None = None
    extra_text_rate: float | None = None
    # Input tokens over successful translations (PAR-50): all of them, those read from the
    # provider's prompt cache, and those written to it.
    input_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0

    @property
    def cached_input_share(self) -> float | None:
        """Share of input tokens read from the cache; None when no input was counted."""
        return self.cache_read_input_tokens / self.input_tokens if self.input_tokens else None


def summarize(results: list[ItemResult]) -> list[SummaryRow]:
    """Group by (pair, mode).

    Errored items count toward n and errors only: quality metrics (chrF, term
    accuracy, forbidden) are over successful translations, so an outage never
    looks like a terminology failure.
    """
    groups: dict[tuple[str, str], list[ItemResult]] = defaultdict(list)
    for r in results:
        groups[(r.pair, r.mode)].append(r)

    rows = []
    for (pair, mode), group in sorted(groups.items()):
        ok = [r for r in group if r.hypothesis is not None and r.result is not None]
        comet_values = [r.comet for r in ok if r.comet is not None]
        costs = [
            r.result.usage.cost_usd for r in ok if r.result and r.result.usage.cost_usd is not None
        ]
        sources = sorted({r.result.usage.pricing or "unknown" for r in ok if r.result})
        llm = [r for r in ok if r.result and r.result.prompt_version is not None]
        numbering_failures = sum(
            NUMBERING_WARNING in r.result.warnings for r in llm if r.result is not None
        )
        usages = [r.result.usage for r in ok if r.result is not None]
        extra_text = sum(
            any(w in r.result.warnings for w in EXTRA_TEXT_WARNINGS)
            for r in ok
            if r.result is not None
        )
        rows.append(
            SummaryRow(
                pair=pair,
                mode=mode,
                n=len(group),
                errors=len(group) - len(ok),
                chrf=chrf([r.hypothesis or "" for r in ok], [r.reference for r in ok])
                if ok
                else None,
                term_accuracy=term_accuracy([r.expected_terms for r in ok]),
                forbidden=forbidden_count([r.expected_terms for r in ok]),
                memory_hit_rate=sum(r.memory_matches > 0 for r in ok) / len(ok)
                if ok and "memory" in group[0].features
                else None,
                comet=statistics.fmean(comet_values) if comet_values else None,
                avg_latency_ms=statistics.fmean(r.result.latency_ms for r in ok if r.result)
                if ok
                else None,
                cost_usd=sum(costs) if costs else None,
                cost_per_1k_items=1000 * sum(costs) / len(costs) if costs else None,
                pricing="+".join(sources) if sources else None,
                numbering_failures=numbering_failures if llm else None,
                numbering_failure_rate=numbering_failures / len(llm) if llm else None,
                extra_text=extra_text if ok else None,
                extra_text_rate=extra_text / len(ok) if ok else None,
                input_tokens=sum(u.input_tokens for u in usages),
                cache_read_input_tokens=sum(u.cache_read_input_tokens for u in usages),
                cache_creation_input_tokens=sum(u.cache_creation_input_tokens for u in usages),
            )
        )
    return rows


@dataclass(frozen=True)
class Table:
    """One results table as display strings: what summary.md and the eval results page show.

    Both render these same cells, so the page never shows a number the summary does not.
    """

    header: list[str]
    rows: list[list[str]] = field(default_factory=list)


def _fmt(value: float | None, pattern: str) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "–"
    return pattern.format(value)


def score_table(scores: Sequence[ScoreInterval]) -> Table | None:
    """Pair, mode, chrF and term accuracy with intervals; None without scores."""
    if not scores:
        return None
    by_key = {(s.pair, s.mode, s.metric): s for s in scores}
    table = Table(["Pair", "Mode", "chrF", "Term acc.", "N (chrF / terms)"])
    for pair, mode in sorted({(s.pair, s.mode) for s in scores}):
        chrf, term = by_key.get((pair, mode, "chrf")), by_key.get((pair, mode, "term_accuracy"))
        table.rows.append(
            [
                pair,
                mode,
                _score_cell(chrf, "{:.1f}"),
                _score_cell(term, "{:.0f}%"),
                f"{chrf.n if chrf else 0} / {term.n if term else 0}",
            ]
        )
    return table


def _score_cell(interval: ScoreInterval | None, pattern: str) -> str:
    if interval is None:
        return "–"
    low, high = pattern.format(interval.ci_low), pattern.format(interval.ci_high)
    return f"{pattern.format(interval.score)} [{low}, {high}]"


def summary_table(rows: Sequence[SummaryRow]) -> Table:
    """Mode x metric x language pair: the first table of summary.md."""
    show_comet = any(r.comet is not None for r in rows)
    header = ["Pair", "Mode", "N", "chrF", "Term acc.", "TM hit rate", "Forbidden", "Errors"]
    header += ["Numbering failures", "Extra text"]
    header += ["COMET"] if show_comet else []
    header += ["Avg latency (ms)", "Cached input", "Cost (USD)", "Cost / 1k items (USD)"]
    table = Table(header)
    for r in rows:
        cells = [
            r.pair,
            r.mode,
            str(r.n),
            _fmt(r.chrf, "{:.1f}"),
            _fmt(r.term_accuracy, "{:.0%}"),
            _fmt(r.memory_hit_rate, "{:.0%}"),
            str(r.forbidden),
            str(r.errors),
            _numbering_cell(r),
            _count_cell(r.extra_text, r.extra_text_rate),
        ]
        cells += [_fmt(r.comet, "{:.3f}")] if show_comet else []
        cells += [
            _fmt(r.avg_latency_ms, "{:.0f}"),
            _fmt(r.cached_input_share, "{:.0%}"),
            _cost_cell(r, r.cost_usd, "{:.4f}"),
            _cost_cell(r, r.cost_per_1k_items, "{:.2f}"),
        ]
        table.rows.append(cells)
    return table


def _cost_cell(row: SummaryRow, value: float | None, pattern: str) -> str:
    if value is None and row.pricing == "not priced":
        return "not priced"
    cell = _fmt(value, pattern)
    return f"{cell} (configured)" if value is not None and row.pricing == "configured" else cell


def _numbering_cell(row: SummaryRow) -> str:
    return _count_cell(row.numbering_failures, row.numbering_failure_rate)


def _count_cell(count: int | None, rate: float | None) -> str:
    if count is None or rate is None:
        return "–"
    return f"{count} ({rate:.0%})"


def _delta(value: float | None, base: float | None, pattern: str) -> str:
    if value is None or base is None or math.isnan(value) or math.isnan(base):
        return "–"
    return pattern.format(value - base)


def _index(comparisons: Sequence[Comparison]) -> dict[ComparisonKey, Comparison]:
    return {(c.table, c.pair, c.mode, c.baseline, c.metric): c for c in comparisons}


def _interval_cell(comparison: Comparison | None, fallback: str, pattern: str) -> str:
    """`+1.8 [+0.4, +3.1] *` from a paired comparison, else the unpaired fallback."""
    if comparison is None:
        return fallback
    marker = " *" if comparison.significant else ""
    low, high = pattern.format(comparison.ci_low), pattern.format(comparison.ci_high)
    return f"{pattern.format(comparison.delta)} [{low}, {high}]{marker}"


def _p_cell(comparison: Comparison | None) -> str:
    if comparison is None:
        return "–"
    return "<0.001" if comparison.p_adjusted < 0.001 else f"{comparison.p_adjusted:.3f}"


class _SignificanceCells:
    """Looks up the comparisons behind one table row."""

    def __init__(
        self, index: dict[ComparisonKey, Comparison], table: str, pair: str, mode: str, base: str
    ) -> None:
        self.chrf = index.get((table, pair, mode, base, "chrf"))
        self.term = index.get((table, pair, mode, base, "term_accuracy"))

    def chrf_cell(self, fallback: str) -> str:
        return _interval_cell(self.chrf, fallback, "{:+.1f}")

    def term_cell(self, fallback: str) -> str:
        return _interval_cell(self.term, fallback, "{:+.0f}")

    def extra_cells(self) -> list[str]:
        """p (chrF), p (term) and paired N."""
        paired = self.chrf.n_paired if self.chrf else None
        return [_p_cell(self.chrf), _p_cell(self.term), "–" if paired is None else str(paired)]


SIGNIFICANCE_HEADER = ["p chrF", "p Term", "Paired N"]


def _model_of(label: str) -> str | None:
    return split_label(label)[1]


def _difference_pairs(rows: Sequence[SummaryRow], baseline: str) -> list[tuple[str, str, str]]:
    """(pair, mode, baseline label) for every row with a baseline row on the same model.

    ``full@m`` is compared with ``glossary@m``, never with another model's `glossary`.
    """
    present = {(r.pair, r.mode) for r in rows}
    found = []
    for r in rows:
        base = join_label(baseline, _model_of(r.mode))
        if r.mode != base and (r.pair, base) in present:
            found.append((r.pair, r.mode, base))
    return found


def _model_pairs(rows: Sequence[SummaryRow]) -> list[tuple[str, str, str]]:
    """(pair, ``<mode>@<model>``, ``<mode>``) where the run has both: model vs default model."""
    present = {(r.pair, r.mode) for r in rows}
    found = []
    for r in rows:
        base, model = split_label(r.mode)
        if model is not None and (r.pair, base) in present:
            found.append((r.pair, r.mode, base))
    return found


def difference_table(
    rows: Sequence[SummaryRow], baseline: str, comparisons: Sequence[Comparison] = ()
) -> Table | None:
    """Each mode minus `baseline` on the same model; None when the run has no such pair."""
    by_key = {(r.pair, r.mode): r for r in rows}
    pairs = _difference_pairs(rows, baseline)
    if not pairs:
        return None
    index = _index(comparisons)
    multi_model = any(_model_of(r.mode) for r in rows)
    header = ["Pair", "Mode"] + (["vs"] if multi_model else [])
    header += ["Δ chrF", "Δ Term acc. (pp)", "TM hit rate"]
    header += SIGNIFICANCE_HEADER if index else []
    table = Table(header)
    for pair, mode, base_label in pairs:
        r, b = by_key[(pair, mode)], by_key[(pair, base_label)]
        found = _SignificanceCells(index, DIFFERENCE_TABLE, pair, mode, base_label)
        cells = [r.pair, r.mode] + ([base_label] if multi_model else [])
        cells += [
            found.chrf_cell(_delta(r.chrf, b.chrf, "{:+.1f}")),
            found.term_cell(_points(r.term_accuracy, b.term_accuracy)),
            _fmt(r.memory_hit_rate, "{:.0%}"),
        ]
        cells += found.extra_cells() if index else []
        table.rows.append(cells)
    return table


def is_ablation_mode(mode: str) -> bool:
    base = split_label(mode)[0]
    return base == Mode.FULL.value or base.startswith(LEAVE_ONE_OUT_PREFIX)


def _ablation_models(rows: Sequence[SummaryRow]) -> list[str | None]:
    """Models (None = default) that have `full` or a leave-one-out row, default first."""
    models = {_model_of(r.mode) for r in rows if is_ablation_mode(r.mode)}
    return sorted(models, key=lambda m: (m is not None, m or ""))


def contribution_table(
    rows: Sequence[SummaryRow], comparisons: Sequence[Comparison] = ()
) -> tuple[Table, list[str]]:
    """`full` minus `full-minus-<feature>` per pair and feature, and the modes it lacks.

    A feature whose modes are missing gets no row; its missing modes are returned,
    sorted, so the caller can say which to add.
    """
    index = _index(comparisons)
    by_key = {(r.pair, r.mode): r for r in rows}
    features = FEATURES[Mode.FULL].enabled
    header = [
        "Pair",
        "Feature",
        "Δ chrF",
        "Δ Term acc. (pp)",
        "Δ Forbidden",
        "Δ Cost (USD)",
        "Δ Avg latency (ms)",
        "Errors (full / without)",
    ]
    header += SIGNIFICANCE_HEADER if index else []
    table = Table(header)
    missing: set[str] = set()
    for pair, model in itertools.product(sorted({r.pair for r in rows}), _ablation_models(rows)):
        full_mode = join_label(Mode.FULL.value, model)
        full = by_key.get((pair, full_mode))
        for feature in features:
            without_mode = join_label(leave_one_out(feature).value, model)
            without = by_key.get((pair, without_mode))
            if full is None or without is None:
                missing.update(
                    m for m, row in ((full_mode, full), (without_mode, without)) if row is None
                )
                continue
            found = _SignificanceCells(index, CONTRIBUTION_TABLE, pair, full_mode, without_mode)
            cells = [
                pair,
                feature if model is None else f"{feature} @ {model}",
                found.chrf_cell(_delta(full.chrf, without.chrf, "{:+.1f}")),
                found.term_cell(_points(full.term_accuracy, without.term_accuracy)),
                f"{full.forbidden - without.forbidden:+d}",
                _delta(full.cost_usd, without.cost_usd, "{:+.4f}"),
                _delta(full.avg_latency_ms, without.avg_latency_ms, "{:+.0f}"),
                f"{full.errors} / {without.errors}",
            ]
            cells += found.extra_cells() if index else []
            table.rows.append(cells)
    return table, sorted(missing)


def _percent_points(value: float | None, base: float | None) -> float | None:
    if value is None or base is None or math.isnan(value) or math.isnan(base):
        return None
    return 100 * (value - base)


def _points(value: float | None, base: float | None) -> str:
    term = _percent_points(value, base)
    return "–" if term is None else f"{term:+.0f}"


def model_table(rows: Sequence[SummaryRow], comparisons: Sequence[Comparison] = ()) -> Table | None:
    """``<mode>@<model>`` minus ``<mode>`` on the default model; None without such a pair."""
    pairs = _model_pairs(rows)
    if not pairs:
        return None
    index = _index(comparisons)
    by_key = {(r.pair, r.mode): r for r in rows}
    header = [
        "Pair",
        "Mode",
        "vs",
        "Δ chrF",
        "Δ Term acc. (pp)",
        "Δ Forbidden",
        "Δ Avg latency (ms)",
        "Errors (model / default)",
    ]
    header += SIGNIFICANCE_HEADER if index else []
    table = Table(header)
    for pair, mode, base_label in pairs:
        r, b = by_key[(pair, mode)], by_key[(pair, base_label)]
        found = _SignificanceCells(index, MODEL_TABLE, pair, mode, base_label)
        cells = [
            pair,
            mode,
            base_label,
            found.chrf_cell(_delta(r.chrf, b.chrf, "{:+.1f}")),
            found.term_cell(_points(r.term_accuracy, b.term_accuracy)),
            f"{r.forbidden - b.forbidden:+d}",
            _delta(r.avg_latency_ms, b.avg_latency_ms, "{:+.0f}"),
            f"{r.errors} / {b.errors}",
        ]
        cells += found.extra_cells() if index else []
        table.rows.append(cells)
    return table


def _domain_pairs(rows: Sequence[SummaryRow]) -> list[tuple[str, str, str]]:
    """(pair, ``<mode>``, ``<mode>-no-domain``) where the run has both."""
    present = {(r.pair, r.mode) for r in rows}
    found = []
    for r in rows:
        with_domain = with_domain_label(r.mode)
        if with_domain is not None and (r.pair, with_domain) in present:
            found.append((r.pair, with_domain, r.mode))
    return found


def domain_table(
    rows: Sequence[SummaryRow], comparisons: Sequence[Comparison] = ()
) -> Table | None:
    """``<mode>`` minus ``<mode>-no-domain``; None without such a pair."""
    pairs = _domain_pairs(rows)
    if not pairs:
        return None
    index = _index(comparisons)
    by_key = {(r.pair, r.mode): r for r in rows}
    header = ["Pair", "Mode", "vs", "Δ chrF", "Δ Term acc. (pp)", "Δ Forbidden"]
    header += SIGNIFICANCE_HEADER if index else []
    table = Table(header)
    for pair, mode, base_label in pairs:
        r, b = by_key[(pair, mode)], by_key[(pair, base_label)]
        found = _SignificanceCells(index, DOMAIN_TABLE, pair, mode, base_label)
        cells = [
            pair,
            mode,
            base_label,
            found.chrf_cell(_delta(r.chrf, b.chrf, "{:+.1f}")),
            found.term_cell(_points(r.term_accuracy, b.term_accuracy)),
            f"{r.forbidden - b.forbidden:+d}",
        ]
        cells += found.extra_cells() if index else []
        table.rows.append(cells)
    return table


def comparison_requests(rows: Sequence[SummaryRow]) -> list[ComparisonRequest]:
    """The comparisons behind the difference, contribution, model and domain tables."""
    present = {(r.pair, r.mode) for r in rows}
    requests = [
        ComparisonRequest(DIFFERENCE_TABLE, pair, mode, base)
        for pair, mode, base in _difference_pairs(rows, Mode.GLOSSARY.value)
    ]
    for pair, model in itertools.product(sorted({r.pair for r in rows}), _ablation_models(rows)):
        full = join_label(Mode.FULL.value, model)
        if (pair, full) not in present:
            continue
        for feature in FEATURES[Mode.FULL].enabled:
            without = join_label(leave_one_out(feature).value, model)
            if (pair, without) in present:
                requests.append(ComparisonRequest(CONTRIBUTION_TABLE, pair, full, without))
    requests += [
        ComparisonRequest(MODEL_TABLE, pair, mode, base) for pair, mode, base in _model_pairs(rows)
    ]
    requests += [
        ComparisonRequest(DOMAIN_TABLE, pair, mode, base)
        for pair, mode, base in _domain_pairs(rows)
    ]
    return requests
