"""Does review write-back improve later translations? (PAR-63)

The test set is split by translation unit (an item id without its direction
suffix, so both directions of a clause stay together). In each document the
first ``review_fraction`` of units is the reviewed part: its references are
written back to translation memory as reviewed translations through the real
write path (`translation_memory.review.write_reviews`). The rest is the
evaluated part, translated in ``full`` mode twice, against the memory without
and with the write-back, and compared item by item with the same paired
statistics as every eval run (`eval.significance`).

The eval leakage guard still applies: an evaluated item's own source and
reference are excluded from retrieval whatever the entry's origin, so the gain
comes only from other, reviewed units.
"""

import math
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from parlance.eval.dataset import EvalItem
from parlance.eval.report import SummaryRow, summarize
from parlance.eval.runner import ItemResult, Translate, run_eval
from parlance.eval.significance import (
    Comparison,
    ComparisonRequest,
    SignificanceConfig,
    compare_all,
)
from parlance.models import GlossaryTerm, Mode, ReviewDecision, ReviewOutcome
from parlance.pipeline.modes import mode_variant
from parlance.translation_memory.repository import WritableTranslationMemoryRepository
from parlance.translation_memory.review import Clock, utc_now, write_reviews

BASELINE_LABEL = "full"
WRITE_BACK_LABEL = "full+write-back"
TABLE = "write-back"
REVIEWER = "write-back-experiment (test set reference)"


def unit_id(item: EvalItem) -> str:
    """The item id without its ``-<source>-<target>`` direction suffix."""
    suffix = f"-{item.source_lang}-{item.target_lang}"
    return item.id.removesuffix(suffix)


@dataclass(frozen=True)
class Split:
    """Reviewed part (written back) and evaluated part of a test set."""

    reviewed: list[EvalItem]
    evaluated: list[EvalItem]


def split_by_unit(items: Sequence[EvalItem], review_fraction: float = 0.5) -> Split:
    """First ``review_fraction`` of each document's units (in test set order) is reviewed."""
    if not 0 < review_fraction < 1:
        raise ValueError(f"review_fraction must be between 0 and 1, got {review_fraction}")
    units: dict[str, list[str]] = defaultdict(list)
    for item in items:
        unit = unit_id(item)
        if unit not in units[item.doc_id]:
            units[item.doc_id].append(unit)
    reviewed_units = {
        unit
        for doc_units in units.values()
        for unit in doc_units[: math.ceil(review_fraction * len(doc_units))]
    }
    reviewed = [i for i in items if unit_id(i) in reviewed_units]
    evaluated = [i for i in items if unit_id(i) not in reviewed_units]
    return Split(reviewed=reviewed, evaluated=evaluated)


def reference_decisions(items: Sequence[EvalItem], request_id: str) -> list[ReviewDecision]:
    """Each reviewed item's reference as a reviewer's translation of its source."""
    return [
        ReviewDecision(
            action="correct",
            source_text=item.source,
            target_text=item.reference,
            source_lang=item.source_lang,
            target_lang=item.target_lang,
            source_locale=item.source_locale,
            target_locale=item.target_locale,
            domain=item.domain,
            reviewer=REVIEWER,
            request_id=f"{request_id}:{item.id}",
        )
        for item in items
    ]


@dataclass(frozen=True)
class WriteBackRun:
    """Everything the experiment produced."""

    split: Split
    review_outcomes: list[ReviewOutcome]
    results: list[ItemResult]  # baseline then write-back, items in test set order
    rows: list[SummaryRow]
    comparisons: list[Comparison]


def run_write_back_experiment(
    items: Sequence[EvalItem],
    *,
    baseline_translate: Translate,
    write_back_translate: Translate,
    write_back_memory: WritableTranslationMemoryRepository,
    glossary: list[GlossaryTerm],
    review_fraction: float = 0.5,
    concurrency: int = 1,
    significance: SignificanceConfig | None = None,
    request_id: str = "write-back-experiment",
    clock: Clock = utc_now,
    on_progress: Callable[[ItemResult], None] | None = None,
) -> WriteBackRun:
    """Write back the reviewed part, translate the evaluated part twice, compare.

    ``write_back_translate`` must read ``write_back_memory``;
    ``baseline_translate`` must read the same memory without the write-back.
    """
    split = split_by_unit(items, review_fraction)
    outcomes = write_reviews(
        write_back_memory, reference_decisions(split.reviewed, request_id), clock=clock
    )
    rejected = [o for o in outcomes if o.status == "rejected"]
    if rejected:
        raise ValueError(f"{len(rejected)} reference write-backs rejected: {rejected[0].reason}")

    full = mode_variant(Mode.FULL)
    results: list[ItemResult] = []
    for label, translate in (
        (BASELINE_LABEL, baseline_translate),
        (WRITE_BACK_LABEL, write_back_translate),
    ):
        run = run_eval(
            split.evaluated,
            [full],
            translate,
            glossary,
            on_progress,
            concurrency=concurrency,
        )
        results += [r.model_copy(update={"mode": label}) for r in run]

    rows = summarize(results)
    requests = [
        ComparisonRequest(table=TABLE, pair=pair, mode=WRITE_BACK_LABEL, baseline=BASELINE_LABEL)
        for pair in sorted({r.pair for r in results})
    ]
    comparisons = compare_all(results, requests, significance or SignificanceConfig())
    return WriteBackRun(split, outcomes, results, rows, comparisons)


def _number(value: float | None, pattern: str) -> str:
    return "–" if value is None else format(value, pattern)


def _p(comparison: Comparison | None) -> str:
    if comparison is None:
        return "–"
    return "<0.001" if comparison.p_adjusted < 0.001 else f"{comparison.p_adjusted:.3f}"


def render_write_back_report(run: WriteBackRun, header: Sequence[str]) -> str:
    """Markdown summary: per pair, both conditions and the paired difference."""
    by_key = {(row.pair, row.mode): row for row in run.rows}
    by_comparison = {(c.pair, c.metric): c for c in run.comparisons}
    lines = [*header, ""]
    lines += [
        "| Pair | N | chrF without | chrF with write-back | Δ chrF [95% CI] | p (Holm) "
        "| TM hit rate without → with | Δ Term acc. (pp) | Cost (USD) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for pair in sorted({row.pair for row in run.rows}):
        base = by_key.get((pair, BASELINE_LABEL))
        written = by_key.get((pair, WRITE_BACK_LABEL))
        if base is None or written is None:
            continue
        chrf = by_comparison.get((pair, "chrf"))
        terms = by_comparison.get((pair, "term_accuracy"))
        delta = (
            f"{chrf.delta:+.1f} [{chrf.ci_low:+.1f}, {chrf.ci_high:+.1f}]"
            + (" *" if chrf.significant else "")
            if chrf
            else "–"
        )
        term_delta = (
            f"{terms.delta:+.0f} [{terms.ci_low:+.0f}, {terms.ci_high:+.0f}]" if terms else "–"
        )
        hit = f"{_number(base.memory_hit_rate, '.0%')} → {_number(written.memory_hit_rate, '.0%')}"
        cost = (base.cost_usd or 0.0) + (written.cost_usd or 0.0)
        lines.append(
            f"| {pair} | {base.n} | {_number(base.chrf, '.1f')} | {_number(written.chrf, '.1f')} "
            f"| {delta} | {_p(chrf)} | {hit} | {term_delta} | {cost:.4f} |"
        )
    errors = sum(r.error is not None for r in run.results)
    lines += [
        "",
        f"Reviewed part: {len(run.split.reviewed)} items written back as reviewed "
        f"translations; evaluated part: {len(run.split.evaluated)} items per condition. "
        f"Errored calls: {errors}.",
        "",
        "Δ = write-back minus without, on items both conditions translated (paired "
        "bootstrap 95% interval; approximate-randomization p, Holm-corrected per pair "
        "and metric); * = significant at 0.05. TM hit rate = items whose prompt had at "
        "least one memory example.",
    ]
    return "\n".join(lines) + "\n"
