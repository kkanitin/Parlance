"""Write eval outputs to ``runs/<timestamp>/``.

- results.jsonl — one line per (item, mode), including the full pipeline result
- summary.md    — mode x metric x language pair table, each mode's difference
  from `glossary` mode (what the extra context adds) and, when the run has `full`
  and its leave-one-out variants, each feature's marginal contribution. chrF
  and term accuracy differences carry a 95% interval and a p-value (ADR 0006)
- comparisons.json — those differences, machine-readable, with raw and
  Holm-adjusted p-values
- manifest.json — everything needed to reproduce or compare the run
"""

import itertools
import json
import math
import statistics
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from parlance.eval.dataset_reviews import DATASET_REVIEWS
from parlance.eval.flagging import (
    BAD_CHRF_BELOW,
    FlagRow,
    QualityCoverage,
    flagging_rows,
    quality_coverage,
    render_flagging,
)
from parlance.eval.metrics import chrf, forbidden_count, term_accuracy
from parlance.eval.runner import ItemResult
from parlance.eval.significance import (
    Comparison,
    ComparisonRequest,
    MetricName,
    ScoreInterval,
    SignificanceConfig,
    compare_all,
    score_intervals,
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
# Below this many paired items, intervals are wide and p-values unstable.
SMALL_SAMPLE = 50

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


def markdown_table(table: Table) -> list[str]:
    return [
        "| " + " | ".join(table.header) + " |",
        "|" + "---|" * len(table.header),
        *("| " + " | ".join(cells) + " |" for cells in table.rows),
    ]


def _fmt(value: float | None, pattern: str) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "–"
    return pattern.format(value)


def render_summary(
    rows: list[SummaryRow],
    manifest: dict[str, Any],
    comparisons: Sequence[Comparison] = (),
    flagging: Sequence[FlagRow] = (),
    coverage: Sequence[QualityCoverage] = (),
    *,
    scores: Sequence[ScoreInterval] = (),
) -> str:
    """Markdown summary with a caveat when the data is synthetic.

    With `comparisons`, chrF and term accuracy differences are the paired
    differences with their interval, a significance marker and a p-value.
    """
    lines = [
        f"# Parlance eval — {manifest['started_at']}",
        "",
        f"- Dataset: `{manifest['dataset']}` ({manifest['items']} items, "
        f"origin: {', '.join(manifest['origins'])}, sha256 `{manifest['dataset_sha256'][:12]}`"
        + (f", version `{manifest['dataset_version']}`" if manifest.get("dataset_version") else "")
        + ")",
        *_subset_line(manifest.get("subset")),
        f"- LLM: `{manifest['llm_model']}`"
        + (f" at `{manifest['llm_endpoint']}`" if manifest.get("llm_endpoint") else "")
        + f" (requested temperature {manifest['llm_temperature']})",
        *_other_models(manifest),
        f"- Prompt template: `{manifest['prompt_template'] or '–'}`",
        *_run_line(manifest),
        f"- Git: `{manifest['git_sha'] or 'unknown'}`",
        "",
    ]
    if manifest["origins"] == ["synthetic"]:
        lines += [
            "> **Synthetic smoke set.** These numbers show the pipeline runs end to end. "
            "They are not evidence of translation quality: references were written for "
            "testing and have not been reviewed by a native speaker.",
            "",
        ]
    pending = (manifest.get("review_status") or {}).get("pending", 0)
    known = DATASET_REVIEWS.get(manifest.get("dataset_version") or "")
    if pending and known is not None:  # e.g. published unreviewed: no native review planned
        level, text = known
        lines += [f"> **Review: {level}.** {text} Treat the numbers as preliminary.", ""]
    elif pending:
        lines += [
            f"> **Native review pending for {pending} of {manifest['items']} items.** "
            "References and expected terms of those items are not yet confirmed by a "
            "native speaker; treat the numbers as preliminary.",
            "",
        ]
    lines += markdown_table(summary_table(rows))
    lines += [
        "",
        "Term acc. = labelled expected terms rendered with the approved translation "
        "(micro-average). TM hit rate = items whose prompt had at least one translation memory "
        "example. Forbidden = outputs using a banned variant. Numbering failures = LLM outputs "
        "that lost the `[n]` segment numbering (the text is kept but not aligned to segments; "
        "weak models do this more). Extra text = outputs much longer than the source needs or "
        "with markdown the source does not have (often an added explanation, a repeated "
        "sentence or invented content; review them). Cached input = share of input tokens read "
        "from the provider's prompt cache (billed at about a tenth). Cost / 1k items = mean "
        'cost of a successful item x 1,000; "not priced" = LiteLLM has no price for the model '
        "(usual for local models; set PARLANCE_LLM_USD_PER_1K_INPUT_TOKENS/_OUTPUT_TOKENS), and"
        ' "(configured)" marks a cost from those rates. Quality columns exclude errored items.',
    ]
    lines += render_score_intervals(scores, manifest.get("significance"))
    lines += _render_differences(rows, Mode.GLOSSARY.value, comparisons)
    lines += render_contributions(rows, comparisons)
    lines += render_model_comparison(rows, comparisons)
    lines += render_domain_comparison(rows, comparisons)
    if comparisons:
        lines += _significance_notes(comparisons, manifest.get("significance"))
    lines += render_flagging(flagging, BAD_CHRF_BELOW, coverage=coverage)
    memory = manifest.get("translation_memory")
    if memory:
        snapshot = memory["snapshot"]
        lines += [
            "",
            f"Translation memory: {memory['source']}, {snapshot['rows']} rows, "
            f"embedder `{snapshot['embedder'] or '–'}`, limit {memory['limit']}, "
            f"min score {memory['min_score']}. Leakage guard: {memory['leakage_rule']}",
        ]
    return "\n".join(lines) + "\n"


def render_score_intervals(
    scores: Sequence[ScoreInterval], settings: dict[str, Any] | None
) -> list[str]:
    """Each mode's chrF and term accuracy with a bootstrap interval (PAR-109)."""
    table = score_table(scores)
    if table is None:
        return []
    confidence = f"{settings['confidence']:.0%}" if settings else "95%"
    return [
        "",
        f"## Scores with {confidence} intervals",
        "",
        *markdown_table(table),
        "",
        f"Each cell reads `score [{confidence} interval]`: a bootstrap over that mode's own "
        "successful items, so it shows how precisely one score is measured on this set. "
        "To compare modes use the paired differences below, which are tighter.",
    ]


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


def _subset_line(subset: dict[str, Any] | None) -> list[str]:
    """Header line naming a smaller fixed test set, so it is never taken for the full one."""
    if not subset:
        return []
    line = (
        f"- Subset **{subset['name'].upper()}**: {subset['items']} of the {subset['of']} items "
        f"in `{subset['source']}` (seed {subset['seed']}). It shows only larger differences "
        "than the full set; use the full set for published numbers."
    )
    if not subset.get("matches_record"):
        line += " **The file differs from what subsets.json records; regenerate it.**"
    return [line]


def _run_line(manifest: dict[str, Any]) -> list[str]:
    """Concurrency and rate-limit retries (PAR-53, PAR-54); none for older manifests."""
    if "concurrency" not in manifest:
        return []
    retries = manifest.get("rate_limit_retries", 0)
    return [
        f"- Concurrency: {manifest['concurrency']} model calls at a time; "
        f"{retries} rate-limit {'retry' if retries == 1 else 'retries'}"
    ]


def _other_models(manifest: dict[str, Any]) -> list[str]:
    """Header lines for models other than the default (`<mode>@<model>` variants)."""
    lines = []
    for model, info in (manifest.get("llm_models") or {}).items():
        if model == manifest["llm_model"]:
            continue
        endpoint = (info or {}).get("endpoint")
        lines.append(
            f"- Also: `{model}`" + (f" at `{endpoint}`" if endpoint else "") + " (`<mode>@` rows)"
        )
    return lines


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


def _render_differences(
    rows: list[SummaryRow], baseline: str, comparisons: Sequence[Comparison] = ()
) -> list[str]:
    """Per pair: each other mode minus the baseline mode on the same model."""
    table = difference_table(rows, baseline, comparisons)
    if table is None:
        return []
    return ["", f"## Difference vs `{baseline}`", "", *markdown_table(table)]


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


def _is_ablation_mode(mode: str) -> bool:
    base = split_label(mode)[0]
    return base == Mode.FULL.value or base.startswith(LEAVE_ONE_OUT_PREFIX)


def _ablation_models(rows: Sequence[SummaryRow]) -> list[str | None]:
    """Models (None = default) that have `full` or a leave-one-out row, default first."""
    models = {_model_of(r.mode) for r in rows if _is_ablation_mode(r.mode)}
    return sorted(models, key=lambda m: (m is not None, m or ""))


def render_contributions(
    rows: list[SummaryRow], comparisons: Sequence[Comparison] = ()
) -> list[str]:
    """Per pair and feature: `full` minus `full-minus-<feature>` (the feature's marginal effect).

    Built from the summary rows, so errored items are excluded exactly as in
    `summarize()`. Only shown when the run has `full` or a leave-one-out mode; a
    feature whose modes are missing is listed in a note instead of the table.
    With `comparisons`, Δ chrF and Δ Term acc. are paired differences with
    their interval and p-value.
    """
    if not any(_is_ablation_mode(r.mode) for r in rows):
        return []
    table, missing = contribution_table(rows, comparisons)
    lines = ["", "## Feature contribution (`full` minus `full-minus-<feature>`)", ""]
    if table.rows:
        lines += [
            *markdown_table(table),
            "",
            "Each row is `full` minus `full` without that feature, so a positive Δ chrF or "
            "Δ Term acc. means the feature helps, and a negative Δ Forbidden means it prevents "
            "banned variants. Δ Cost and Δ Avg latency are what the feature adds. Errored items "
            "are excluded from both sides, as in the table above."
            + (
                " Δ chrF and Δ Term acc. use only items both modes translated; the other "
                "columns come from the main table, so they can cover different items when "
                "the error counts differ."
                if comparisons
                else ""
            ),
        ]
    if missing:
        modes = ", ".join(f"`{m}`" for m in missing)
        lines += ([""] if table.rows else []) + [
            f"> Add {modes} to `--modes` (or run `--ablation`) to measure every "
            "feature's contribution."
        ]
    return lines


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


def _significance_notes(
    comparisons: Sequence[Comparison], settings: dict[str, Any] | None
) -> list[str]:
    """How to read the interval cells, and a warning when samples are small."""
    confidence = f"{settings['confidence']:.0%}" if settings else "95%"
    alpha = settings["alpha"] if settings else 0.05
    lines = [
        "",
        f"Δ chrF and Δ Term acc. cells read `difference [{confidence} interval]`, computed on "
        "the items both modes translated (Paired N; term accuracy uses only the items with "
        "labelled terms). `*` marks a difference with p < "
        f"{alpha} after Holm correction within each table, language pair and metric. "
        "p chrF and p Term are those corrected p-values (paired approximate randomization); "
        "raw p-values are in `comparisons.json`.",
    ]
    smallest = min(c.n_paired for c in comparisons)
    if smallest < SMALL_SAMPLE:
        lines += [
            "",
            f"> **Small sample.** Some comparisons have fewer than {SMALL_SAMPLE} paired items "
            f"(smallest: {smallest}). Intervals are wide and a difference that is not marked "
            "`*` may still be real; treat these as rough.",
        ]
    return lines


def _percent_points(value: float | None, base: float | None) -> float | None:
    if value is None or base is None or math.isnan(value) or math.isnan(base):
        return None
    return 100 * (value - base)


def _points(value: float | None, base: float | None) -> str:
    term = _percent_points(value, base)
    return "–" if term is None else f"{term:+.0f}"


def render_model_comparison(
    rows: list[SummaryRow], comparisons: Sequence[Comparison] = ()
) -> list[str]:
    """Per pair: each ``<mode>@<model>`` minus the same mode on the default model.

    Shown only when the run has both. A positive Δ chrF means the named model
    scores higher than the default one with the same context.
    """
    table = model_table(rows, comparisons)
    if table is None:
        return []
    return [
        "",
        "## Model comparison (`<mode>@<model>` minus `<mode>` on the default model)",
        "",
        *markdown_table(table),
        "",
        "Each row is the named model minus the default model in the same mode, so a "
        "negative Δ chrF is what switching models costs, and comparing rows across modes "
        "shows whether glossary and memory narrow the gap. Errored items are excluded.",
    ]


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


def render_domain_comparison(
    rows: list[SummaryRow], comparisons: Sequence[Comparison] = ()
) -> list[str]:
    """Per pair: each mode minus the same mode sent with no domain (PAR-107).

    Shown only when the run has both. A positive Δ chrF is what the item's domain
    (its glossary, memory, register wording and domain section) adds.
    """
    table = domain_table(rows, comparisons)
    if table is None:
        return []
    return [
        "",
        "## Domain (`<mode>` minus `<mode>-no-domain`)",
        "",
        *markdown_table(table),
        "",
        "`-no-domain` sends every request with no domain: no glossary terms or translation "
        "memory in the prompt and neutral register wording. Term accuracy is still scored "
        "against the item's own domain glossary. Errored items are excluded.",
    ]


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


def write_run(
    out_dir: Path,
    results: list[ItemResult],
    manifest: dict[str, Any],
    significance: SignificanceConfig | None = None,
) -> list[SummaryRow]:
    """Write results.jsonl, comparisons.json, summary.md and manifest.json.

    Returns the summary rows.
    """
    significance = significance or SignificanceConfig()
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "results.jsonl").open("w", encoding="utf-8") as handle:
        for r in results:
            handle.write(r.model_dump_json() + "\n")
    rows = summarize(results)
    comparisons = compare_all(results, comparison_requests(rows), significance)
    scores = score_intervals(results, significance)
    flagging = flagging_rows(results)
    coverage = quality_coverage(results)
    manifest = {
        **manifest,
        "significance": significance.to_manifest(),
        "summary": [row.model_dump() for row in rows],
    }
    if flagging:  # needs-review flagging (PAR-67); absent for runs without segment signals
        manifest["flagging"] = {
            "bad_chrf_below": BAD_CHRF_BELOW,
            "rows": [row.model_dump() for row in flagging],
            "quality_coverage": [c.model_dump() for c in coverage],
        }
    (out_dir / "comparisons.json").write_text(
        json.dumps(
            {
                "significance": manifest["significance"],
                "comparisons": [c.model_dump() for c in comparisons],
                "scores": [s.model_dump() for s in scores],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "summary.md").write_text(
        render_summary(rows, manifest, comparisons, flagging, coverage, scores=scores),
        encoding="utf-8",
    )
    return rows
