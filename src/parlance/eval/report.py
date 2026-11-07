"""Write eval outputs to ``runs/<timestamp>/``.

- results.jsonl — one line per (item, mode), including the full pipeline result
- summary.md    — mode x metric x language pair table, each mode's difference
  from `glossary` mode (what the extra context adds) and, when the run has `full`
  and its leave-one-out variants, each feature's marginal contribution
- manifest.json — everything needed to reproduce or compare the run
"""

import json
import math
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from parlance.eval.metrics import chrf, forbidden_count, term_accuracy
from parlance.eval.runner import ItemResult
from parlance.models import Mode
from parlance.pipeline.modes import FEATURES, LEAVE_ONE_OUT_PREFIX, leave_one_out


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
            )
        )
    return rows


def _fmt(value: float | None, pattern: str) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "–"
    return pattern.format(value)


def render_summary(rows: list[SummaryRow], manifest: dict[str, Any]) -> str:
    """Markdown summary with a caveat when the data is synthetic."""
    lines = [
        f"# Parlance eval — {manifest['started_at']}",
        "",
        f"- Dataset: `{manifest['dataset']}` ({manifest['items']} items, "
        f"origin: {', '.join(manifest['origins'])}, sha256 `{manifest['dataset_sha256'][:12]}`)",
        f"- LLM: `{manifest['llm_model']}` (requested temperature {manifest['llm_temperature']})",
        f"- Prompt template: `{manifest['prompt_template'] or '–'}`",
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
    show_comet = any(r.comet is not None for r in rows)
    header = ["Pair", "Mode", "N", "chrF", "Term acc.", "TM hit rate", "Forbidden", "Errors"]
    header += ["COMET"] if show_comet else []
    header += ["Avg latency (ms)", "Cost (USD)"]
    lines += ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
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
        ]
        cells += [_fmt(r.comet, "{:.3f}")] if show_comet else []
        cells += [_fmt(r.avg_latency_ms, "{:.0f}"), _fmt(r.cost_usd, "{:.4f}")]
        lines.append("| " + " | ".join(cells) + " |")
    lines += [
        "",
        "Term acc. = labelled expected terms rendered with the approved translation "
        "(micro-average). TM hit rate = items whose prompt had at least one translation "
        "memory example. Forbidden = outputs using a banned variant. "
        "Quality columns exclude errored items.",
    ]
    lines += _render_differences(rows, baseline=Mode.GLOSSARY.value)
    lines += render_contributions(rows)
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


def _delta(value: float | None, base: float | None, pattern: str) -> str:
    if value is None or base is None or math.isnan(value) or math.isnan(base):
        return "–"
    return pattern.format(value - base)


def _render_differences(rows: list[SummaryRow], baseline: str) -> list[str]:
    """Per pair: each other LLM mode minus the baseline mode (chrF points, term acc. pp)."""
    base = {r.pair: r for r in rows if r.mode == baseline}
    others = [r for r in rows if r.mode != baseline and r.pair in base]
    if not others:
        return []
    lines = [
        "",
        f"## Difference vs `{baseline}`",
        "",
        "| Pair | Mode | Δ chrF | Δ Term acc. (pp) | TM hit rate |",
        "|---|---|---|---|---|",
    ]
    for r in others:
        b = base[r.pair]
        term = None if r.term_accuracy is None or b.term_accuracy is None else 100 * r.term_accuracy
        term_base = None if b.term_accuracy is None else 100 * b.term_accuracy
        cells = [
            r.pair,
            r.mode,
            _delta(r.chrf, b.chrf, "{:+.1f}"),
            _delta(term, term_base, "{:+.0f}"),
            _fmt(r.memory_hit_rate, "{:.0%}"),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def _is_ablation_mode(mode: str) -> bool:
    return mode == Mode.FULL.value or mode.startswith(LEAVE_ONE_OUT_PREFIX)


def render_contributions(rows: list[SummaryRow]) -> list[str]:
    """Per pair and feature: `full` minus `full-minus-<feature>` (the feature's marginal effect).

    Built from the summary rows, so errored items are excluded exactly as in
    `summarize()`. Only shown when the run has `full` or a leave-one-out mode; a
    feature whose modes are missing is listed in a note instead of the table.
    """
    if not any(_is_ablation_mode(r.mode) for r in rows):
        return []
    by_key = {(r.pair, r.mode): r for r in rows}
    features = FEATURES[Mode.FULL].enabled
    table: list[str] = []
    missing: set[str] = set()
    for pair in sorted({r.pair for r in rows}):
        full = by_key.get((pair, Mode.FULL.value))
        for feature in features:
            without_mode = leave_one_out(feature).value
            without = by_key.get((pair, without_mode))
            if full is None or without is None:
                missing.update(
                    m
                    for m, row in ((Mode.FULL.value, full), (without_mode, without))
                    if row is None
                )
                continue
            term = _percent_points(full.term_accuracy, without.term_accuracy)
            cells = [
                pair,
                feature,
                _delta(full.chrf, without.chrf, "{:+.1f}"),
                "–" if term is None else f"{term:+.0f}",
                f"{full.forbidden - without.forbidden:+d}",
                _delta(full.cost_usd, without.cost_usd, "{:+.4f}"),
                _delta(full.avg_latency_ms, without.avg_latency_ms, "{:+.0f}"),
                f"{full.errors} / {without.errors}",
            ]
            table.append("| " + " | ".join(cells) + " |")

    lines = ["", "## Feature contribution (`full` minus `full-minus-<feature>`)", ""]
    if table:
        lines += [
            "| Pair | Feature | Δ chrF | Δ Term acc. (pp) | Δ Forbidden | Δ Cost (USD) "
            "| Δ Avg latency (ms) | Errors (full / without) |",
            "|---|---|---|---|---|---|---|---|",
            *table,
            "",
            "Each row is `full` minus `full` without that feature, so a positive Δ chrF or "
            "Δ Term acc. means the feature helps, and a negative Δ Forbidden means it prevents "
            "banned variants. Δ Cost and Δ Avg latency are what the feature adds. Errored items "
            "are excluded from both sides, as in the table above.",
        ]
    if missing:
        modes = ", ".join(f"`{m}`" for m in sorted(missing))
        lines += ([""] if table else []) + [
            f"> Add {modes} to `--modes` (or run `--ablation`) to measure every "
            "feature's contribution."
        ]
    return lines


def _percent_points(value: float | None, base: float | None) -> float | None:
    if value is None or base is None or math.isnan(value) or math.isnan(base):
        return None
    return 100 * (value - base)


def write_run(
    out_dir: Path, results: list[ItemResult], manifest: dict[str, Any]
) -> list[SummaryRow]:
    """Write results.jsonl, summary.md and manifest.json; return the summary rows."""
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "results.jsonl").open("w", encoding="utf-8") as handle:
        for r in results:
            handle.write(r.model_dump_json() + "\n")
    rows = summarize(results)
    manifest = {**manifest, "summary": [row.model_dump() for row in rows]}
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "summary.md").write_text(render_summary(rows, manifest), encoding="utf-8")
    return rows
