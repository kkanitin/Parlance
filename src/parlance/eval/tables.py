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
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from parlance.eval.runner import ItemResult
from parlance.eval.significance import (
    Comparison,
    ComparisonRequest,
    MetricName,
    ScoreInterval,
)
from parlance.models import Mode, TranslationResult, Usage
from parlance.naturalize.meaning import (
    MEANING_CHECK_FAILED_WARNING,
    MEANING_CHECK_NUMBERING_WARNING,
)
from parlance.naturalize.rewriter import (
    NATURALIZE_EMPTY_WARNING,
    NATURALIZE_FAILED_WARNING,
    NATURALIZE_NUMBERING_WARNING,
)
from parlance.output_check import EXTRA_TEXT_WARNINGS
from parlance.pipeline.modes import (
    FEATURES,
    LEAVE_ONE_OUT_PREFIX,
    join_label,
    leave_one_out,
    split_label,
    with_domain_label,
)
from parlance.pipeline.runner import (
    CRITIQUE_CALL_FAILED_WARNING,
    NATURALIZE_SKIPPED_WARNING,
    NUMBERING_WARNING,
    REFINE_SKIPPED_WARNING,
)
from parlance.refine.critic import CRITIQUE_FAILED_WARNING
from parlance.refine.refiner import (
    REFINE_EMPTY_WARNING,
    REFINE_FAILED_WARNING,
    REFINE_NUMBERING_WARNING,
)
from parlance.translation_metrics import chrf, forbidden_count, term_accuracy

DIFFERENCE_TABLE = "difference"

CONTRIBUTION_TABLE = "contribution"

MODEL_TABLE = "model"

DOMAIN_TABLE = "domain"

COMPARISON_TABLE = "comparison"  # any two variants (`eval --compare A:B`, PAR-168)

# Warnings that mean the refine pass kept the draft (or part of it) instead of refining.
# Templated ones are matched on the text before their first field.
REFINE_FALLBACK_WARNINGS = tuple(
    warning.partition("{")[0]
    for warning in (
        REFINE_SKIPPED_WARNING,
        CRITIQUE_CALL_FAILED_WARNING,
        CRITIQUE_FAILED_WARNING,
        REFINE_FAILED_WARNING,
        REFINE_NUMBERING_WARNING,
        REFINE_EMPTY_WARNING,
    )
)
# Warnings that mean the naturalize pass kept every draft of an item: the rewrite was not
# made or not usable (PAR-220). Rejections by the guard are counted apart.
NATURALIZE_FALLBACK_WARNINGS = tuple(
    warning.partition("{")[0]
    for warning in (
        NATURALIZE_SKIPPED_WARNING,
        NATURALIZE_FAILED_WARNING,
        NATURALIZE_NUMBERING_WARNING,
        NATURALIZE_EMPTY_WARNING,
        MEANING_CHECK_FAILED_WARNING,
        MEANING_CHECK_NUMBERING_WARNING,
    )
)
MQM_CATEGORIES = ("accuracy", "terminology", "fluency", "style")
MQM_SEVERITIES = ("minor", "major", "critical")

ComparisonKey = tuple[str, str, str, str, MetricName]  # table, pair, mode, baseline, metric


class SummaryRow(BaseModel):
    """Aggregated metrics for one (language pair, mode)."""

    pair: str
    mode: str
    n: int
    errors: int
    # Items the machine translator does not offer the direction for (PAR-203); not errors.
    unsupported: int = 0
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
    # Segments over successful translations (PAR-168), for per-segment cost and latency;
    # None when nothing succeeded or in manifests written before it.
    segments: int | None = None

    @property
    def cached_input_share(self) -> float | None:
        """Share of input tokens read from the cache; None when no input was counted."""
        return self.cache_read_input_tokens / self.input_tokens if self.input_tokens else None


def summarize(results: list[ItemResult]) -> list[SummaryRow]:
    """Group by (pair, mode).

    Errored items count toward n and errors only: quality metrics (chrF, term
    accuracy, forbidden) are over successful translations, so an outage never
    looks like a terminology failure. Items in a direction the machine translator does
    not offer count toward n and ``unsupported``, not errors.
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
                errors=len(group) - len(ok) - sum(r.unsupported for r in group),
                unsupported=sum(r.unsupported for r in group),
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
                segments=sum(r.result.segments for r in ok if r.result is not None) if ok else None,
            )
        )
    return rows


def without_shared_times(
    rows: Sequence[SummaryRow], manifest: Mapping[str, Any]
) -> list[SummaryRow]:
    """``rows`` with no latency when the run shared answers (`eval --share-answers`): a
    shared answer takes no time, so a variant with more calls would look faster."""
    if not manifest.get("share_answers"):
        return list(rows)
    return [row.model_copy(update={"avg_latency_ms": None}) for row in rows]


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
            str(r.errors) + (f" (+{r.unsupported} unsupported)" if r.unsupported else ""),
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


def comparison_requests(
    rows: Sequence[SummaryRow], compare: Sequence[Sequence[str]] = ()
) -> list[ComparisonRequest]:
    """The comparisons behind the difference, contribution, model, domain and comparison
    tables; ``compare`` holds the comparison table's (variant, baseline) pairs."""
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
    requests += [
        ComparisonRequest(COMPARISON_TABLE, pair, mode, base)
        for pair, mode, base in comparison_pairs(rows, compare)
    ]
    return requests


def comparison_pairs(
    rows: Sequence[SummaryRow], compare: Sequence[Sequence[str]]
) -> list[tuple[str, str, str]]:
    """(language pair, variant, baseline) for each requested pair the language pair has.

    Ordered by language pair, then in the order the pairs were asked for.
    """
    present = {(r.pair, r.mode) for r in rows}
    return [
        (pair, mode, base)
        for pair in sorted({r.pair for r in rows})
        for mode, base in compare
        if (pair, mode) in present and (pair, base) in present
    ]


def per_segment(row: SummaryRow) -> tuple[float | None, float | None]:
    """Cost (USD) and model latency (ms) per segment over the row's successful items."""
    if not row.segments:
        return None, None
    ok = row.n - row.errors - row.unsupported
    cost = None if row.cost_usd is None else row.cost_usd / row.segments
    latency = None if row.avg_latency_ms is None else row.avg_latency_ms * ok / row.segments
    return cost, latency


def comparison_table(
    rows: Sequence[SummaryRow],
    compare: Sequence[Sequence[str]],
    comparisons: Sequence[Comparison] = (),
) -> Table | None:
    """Each requested variant minus its baseline; None when the run has no such pair."""
    pairs = comparison_pairs(rows, compare)
    if not pairs:
        return None
    index = _index(comparisons)
    by_key = {(r.pair, r.mode): r for r in rows}
    header = [
        "Pair",
        "Variant",
        "vs",
        "Δ chrF",
        "Δ Term acc. (pp)",
        "Δ Forbidden",
        "Δ Cost / segment (USD)",
        "Δ Avg latency / segment (ms)",
        "Errors (variant / vs)",
    ]
    header += SIGNIFICANCE_HEADER if index else []
    table = Table(header)
    for pair, mode, base_label in pairs:
        r, b = by_key[(pair, mode)], by_key[(pair, base_label)]
        (r_cost, r_latency), (b_cost, b_latency) = per_segment(r), per_segment(b)
        found = _SignificanceCells(index, COMPARISON_TABLE, pair, mode, base_label)
        cells = [
            pair,
            mode,
            base_label,
            found.chrf_cell(_delta(r.chrf, b.chrf, "{:+.1f}")),
            found.term_cell(_points(r.term_accuracy, b.term_accuracy)),
            f"{r.forbidden - b.forbidden:+d}",
            _delta(r_cost, b_cost, "{:+.5f}"),
            _delta(r_latency, b_latency, "{:+.0f}"),
            f"{r.errors} / {b.errors}",
        ]
        cells += found.extra_cells() if index else []
        table.rows.append(cells)
    return table


class RefineCounts(BaseModel):
    """What the refine pass did in one (language pair, variant), over successful items."""

    pair: str
    mode: str
    items: int
    segments: int
    critiqued: int  # segments sent to the critic
    annotations_by_category: dict[str, int]
    annotations_by_severity: dict[str, int]
    refined: int  # segments whose draft was replaced
    fallbacks: int  # items where the pass kept the draft (`REFINE_FALLBACK_WARNINGS`)
    # Segments needing review before refine (scope `needs_review` only) and after it.
    draft_flagged: int | None
    flagged: int


def refine_counts(results: Sequence[ItemResult]) -> list[RefineCounts]:
    """One `RefineCounts` per (pair, variant) that ran the refine pass, sorted."""
    groups: dict[tuple[str, str], list[TranslationResult]] = defaultdict(list)
    for r in results:
        if r.result is not None and r.result.refine is not None:
            groups[(r.pair, r.mode)].append(r.result)
    counts = []
    for (pair, mode), translations in sorted(groups.items()):
        reports = [t.refine for t in translations if t.refine is not None]
        errors = [
            error
            for t in translations
            for signal in t.segment_signals or []
            for error in signal.critique or []
        ]
        drafts = [report.draft_flagged for report in reports]
        counts.append(
            RefineCounts(
                pair=pair,
                mode=mode,
                items=len(translations),
                segments=sum(t.segments for t in translations),
                critiqued=sum(report.critiqued for report in reports),
                annotations_by_category={
                    c: sum(e.category == c for e in errors) for c in MQM_CATEGORIES
                },
                annotations_by_severity={
                    s: sum(e.severity == s for e in errors) for s in MQM_SEVERITIES
                },
                refined=sum(report.refined for report in reports),
                fallbacks=sum(
                    any(w.startswith(REFINE_FALLBACK_WARNINGS) for w in t.warnings)
                    for t in translations
                ),
                draft_flagged=None if None in drafts else sum(d or 0 for d in drafts),
                flagged=sum(t.review.flagged for t in translations if t.review is not None),
            )
        )
    return counts


def refine_table(counts: Sequence[RefineCounts]) -> Table | None:
    """The refine pass per pair and variant; None when no variant used it."""
    if not counts:
        return None
    table = Table(
        [
            "Pair",
            "Variant",
            "Items",
            "Segments",
            "Sent to critic",
            "Errors (" + " / ".join(MQM_CATEGORIES) + ")",
            "Severity (" + " / ".join(MQM_SEVERITIES) + ")",
            "Segments changed",
            "Fallbacks",
            "Needs review (draft → final)",
        ]
    )
    for c in counts:
        draft = "–" if c.draft_flagged is None else _share(c.draft_flagged, c.segments)
        table.rows.append(
            [
                c.pair,
                c.mode,
                str(c.items),
                str(c.segments),
                str(c.critiqued),
                " / ".join(str(c.annotations_by_category.get(k, 0)) for k in MQM_CATEGORIES),
                " / ".join(str(c.annotations_by_severity.get(k, 0)) for k in MQM_SEVERITIES),
                _share(c.refined, c.segments),
                str(c.fallbacks),
                f"{draft} → {_share(c.flagged, c.segments)}",
            ]
        )
    return table


class NaturalizeCounts(BaseModel):
    """What the naturalize pass did in one (language pair, variant), over successful items.

    Counts and gate names only, never text (PAR-220).
    """

    pair: str
    mode: str
    items: int
    segments: int
    sent: int  # segments sent to the rewrite
    rewritten: int  # segments the model returned changed: what the guard judged
    accepted: int  # rewrites the guard kept
    rejected: int  # rewrites the guard refused; those segments kept the draft
    # Rejected rewrites per reason, summed over items (a rewrite with two reasons counts
    # in both).
    rejection_reasons: dict[str, int]
    # Items where the pass kept every draft because the rewrite failed, lost its
    # numbering or was skipped (`NATURALIZE_FALLBACK_WARNINGS`): not "nothing to change".
    fallbacks: int = 0
    # The rewrite calls' cost over the items whose call had one; None when none had.
    cost_usd: float | None
    # Items whose rewrite call made a request but reported no cost (an unpriced model).
    unpriced_calls: int = 0
    # The meaning check (PAR-237): accepted rewrites it checked, and its calls' cost (None
    # when no call had one; calls without a price are in `meaning_unpriced_calls`).
    meaning_checked: int = 0
    meaning_cost_usd: float | None = None
    meaning_unpriced_calls: int = 0


def naturalize_counts(results: Sequence[ItemResult]) -> list[NaturalizeCounts]:
    """One `NaturalizeCounts` per (pair, variant) that ran the naturalize pass, sorted."""
    groups: dict[tuple[str, str], list[TranslationResult]] = defaultdict(list)
    for r in results:
        if r.result is not None and r.result.naturalize is not None:
            groups[(r.pair, r.mode)].append(r.result)
    counts = []
    for (pair, mode), translations in sorted(groups.items()):
        reports = [t.naturalize for t in translations if t.naturalize is not None]
        reasons: dict[str, int] = defaultdict(int)
        for report in reports:
            for reason, count in report.rejection_reasons.items():
                reasons[reason] += count
        # `Usage()` is "no call" (nothing was sent): neither a cost nor a missing one.
        calls = [report.usage for report in reports if report.usage != Usage()]
        costs = [u.cost_usd for u in calls if u.cost_usd is not None]
        checks = [r.meaning_usage for r in reports if r.meaning_usage != Usage()]
        check_costs = [u.cost_usd for u in checks if u.cost_usd is not None]
        counts.append(
            NaturalizeCounts(
                pair=pair,
                mode=mode,
                items=len(translations),
                segments=sum(t.segments for t in translations),
                sent=sum(report.sent for report in reports),
                rewritten=sum(report.rewritten for report in reports),
                accepted=sum(report.accepted for report in reports),
                rejected=sum(report.rejected for report in reports),
                rejection_reasons=dict(sorted(reasons.items())),
                fallbacks=sum(
                    any(w.startswith(NATURALIZE_FALLBACK_WARNINGS) for w in t.warnings)
                    for t in translations
                ),
                cost_usd=sum(costs) if costs else None,
                unpriced_calls=len(calls) - len(costs),
                meaning_checked=sum(report.meaning_checked for report in reports),
                meaning_cost_usd=sum(check_costs) if check_costs else None,
                meaning_unpriced_calls=len(checks) - len(check_costs),
            )
        )
    return counts


def naturalize_table(counts: Sequence[NaturalizeCounts]) -> Table | None:
    """The naturalize pass per pair and variant; None when no variant used it."""
    if not counts:
        return None
    table = Table(
        [
            "Pair",
            "Variant",
            "Items",
            "Segments",
            "Sent",
            "Rewritten",
            "Accepted",
            "Rejected",
            "Acceptance rate",
            "Rejection reasons",
            "Fallbacks",
            "Rewrite cost (USD)",
            "Meaning-checked",
            "Meaning-check cost (USD)",
        ]
    )
    for c in counts:
        table.rows.append(
            [
                c.pair,
                c.mode,
                str(c.items),
                str(c.segments),
                str(c.sent),
                str(c.rewritten),
                str(c.accepted),
                str(c.rejected),
                f"{c.accepted / c.rewritten:.0%}" if c.rewritten else "–",
                _reasons_cell(c.rejection_reasons),
                str(c.fallbacks),
                _call_cost_cell(c.cost_usd, c.unpriced_calls),
                str(c.meaning_checked),
                _call_cost_cell(c.meaning_cost_usd, c.meaning_unpriced_calls),
            ]
        )
    return table


def _reasons_cell(reasons: dict[str, int]) -> str:
    """`facts 3, terms 1`: most frequent first, ties by name; "–" when there are none."""
    ordered = sorted(((name, n) for name, n in reasons.items() if n), key=lambda x: (-x[1], x[0]))
    return ", ".join(f"{name} {n}" for name, n in ordered) or "–"


def _call_cost_cell(cost_usd: float | None, unpriced_calls: int) -> str:
    if cost_usd is None:
        return "not priced" if unpriced_calls else "–"
    if unpriced_calls:  # some calls had a price and some did not: the sum is partial
        return "unknown"
    return f"{cost_usd:.4f}"


def _share(count: int, total: int) -> str:
    return f"{count} ({count / total:.0%})" if total else str(count)
