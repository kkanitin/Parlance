"""Read finished eval runs back for browsing (PAR-102). Read-only: never starts a run.

A run is any directory under a root that holds a ``manifest.json`` (as written by
`report.write_run` or `writeback`). Its id is ``<root name>/<path under the root>``,
e.g. ``results/2026-11-08-ablation-oic-v0.2`` or ``runs/20261108T125736Z``.
Ids are resolved only through the directories found under the roots, never
joined onto a path, so a request cannot read outside them.

Tables are the cells `report.py` renders into summary.md, rebuilt from
``manifest["summary"]`` and comparisons.json, so the page shows the summary's
numbers. Per-item results need ``results.jsonl``; committed write-ups leave it
out, so a committed run borrows it from the local run with the same start time
and dataset when there is one.
"""

import json
import logging
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from parlance.eval.dataset_reviews import DATASET_REVIEWS, ReviewLevel
from parlance.eval.report import compared_pairs, stored_naturalize_counts, stored_refine_counts
from parlance.eval.runner import ItemResult
from parlance.eval.significance import Comparison, ScoreInterval
from parlance.eval.speed import SPEED_FILE, read_speed, speed_table, stage_table
from parlance.eval.tables import (
    COMPARISON_TABLE,
    CONTRIBUTION_TABLE,
    DIFFERENCE_TABLE,
    DOMAIN_TABLE,
    MODEL_TABLE,
    SummaryRow,
    Table,
    comparison_table,
    contribution_table,
    difference_table,
    domain_table,
    model_table,
    naturalize_table,
    refine_table,
    score_table,
    summary_table,
    without_shared_times,
)
from parlance.models import Mode
from parlance.translation_metrics import chrf

logger = logging.getLogger(__name__)

MANIFEST = "manifest.json"
COMPARISONS = "comparisons.json"
RESULTS = "results.jsonl"


class RunNotFoundError(LookupError):
    """No run (or item) with that id under the configured roots."""


class ReviewNote(BaseModel):
    """How far the test set's references can be trusted; shown wherever scores are."""

    level: ReviewLevel
    text: str


class RunInfo(BaseModel):
    """One line of the run list."""

    id: str
    started_at: str | None
    experiment: str | None  # e.g. "write-back"; None for a plain `parlance eval` run
    dataset: str | None
    dataset_version: str | None
    items: int | None
    models: list[str]
    modes: list[str]
    review: ReviewNote
    items_run_id: str | None  # the run whose results.jsonl holds the per-item results


class NamedTable(BaseModel):
    # "summary", "difference", "contribution", "model", "tokens", "speed", "stages" or a
    # comparison table
    key: str
    title: str
    table: Table


class RunDetail(BaseModel):
    info: RunInfo
    tables: list[NamedTable]
    missing_for_contribution: list[str]  # modes to add to measure every feature
    significance: dict[str, Any] | None
    manifest: dict[str, Any]


class ItemRow(BaseModel):
    """One test item in the item list: its modes' sentence-level scores."""

    item_id: str
    pair: str
    doc_id: str
    source: str
    sentence_chrf: dict[str, float | None]  # mode → sentence chrF; None when the call failed


class ItemPage(BaseModel):
    run_id: str
    items_run_id: str
    pairs: list[str]
    modes: list[str]
    total: int
    offset: int
    limit: int
    rows: list[ItemRow]


class ModeOutput(BaseModel):
    mode: str
    hypothesis: str | None
    sentence_chrf: float | None
    terms: Mapping[str, list[str]]  # hit / missed / forbidden_used term ids
    memory_matches: int
    warnings: list[str]
    error: str | None


class ItemDetail(BaseModel):
    run_id: str
    items_run_id: str
    item_id: str
    pair: str
    doc_id: str
    source: str
    reference: str
    outputs: list[ModeOutput]


@dataclass(frozen=True)
class _Run:
    id: str
    path: Path
    manifest: dict[str, Any]


class RunStore:
    """The eval runs under named roots (e.g. ``{"results": docs/results, "runs": runs}``)."""

    def __init__(self, roots: Mapping[str, Path]) -> None:
        self.roots = dict(roots)

    def _discover(self) -> dict[str, _Run]:
        runs: dict[str, _Run] = {}
        for name, root in self.roots.items():
            if not root.is_dir():
                continue
            for manifest_path in sorted(root.rglob(MANIFEST)):
                run_dir = manifest_path.parent
                run_id = f"{name}/{run_dir.relative_to(root).as_posix()}"
                try:
                    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                except (OSError, ValueError) as exc:
                    logger.warning("Skipping eval run %s: %s", run_id, type(exc).__name__)
                    continue
                if isinstance(manifest, dict):
                    runs[run_id] = _Run(run_id, run_dir, manifest)
        return runs

    def list_runs(self) -> list[RunInfo]:
        """Newest first."""
        runs = self._discover()
        infos = [_info(run, runs) for run in runs.values()]
        return sorted(infos, key=lambda i: (i.started_at or "", i.id), reverse=True)

    def get_run(self, run_id: str) -> RunDetail:
        runs = self._discover()
        run = _find(runs, run_id)
        rows = _summary_rows(run.manifest)
        comparisons = _comparisons(run.path)
        tables = [NamedTable(key="summary", title="Scores per mode", table=summary_table(rows))]
        scores = score_table(_scores(run.path))
        if scores is not None:
            confidence = (run.manifest.get("significance") or {}).get("confidence", 0.95)
            title = f"Scores with {confidence:.0%} intervals"
            tables.append(NamedTable(key="scores", title=title, table=scores))
        difference = difference_table(rows, Mode.GLOSSARY.value, comparisons)
        if difference is not None:
            tables.append(
                NamedTable(key=DIFFERENCE_TABLE, title="Difference vs glossary", table=difference)
            )
        contribution, missing = contribution_table(rows, comparisons)
        if contribution.rows:
            tables.append(
                NamedTable(
                    key=CONTRIBUTION_TABLE,
                    title="Feature contribution (full minus full-minus-<feature>)",
                    table=contribution,
                )
            )
        models = model_table(rows, comparisons)
        if models is not None:
            tables.append(
                NamedTable(
                    key=MODEL_TABLE,
                    title="Model comparison (<mode>@<model> minus <mode> on the default model)",
                    table=models,
                )
            )
        domains = domain_table(rows, comparisons)
        if domains is not None:
            tables.append(
                NamedTable(
                    key=DOMAIN_TABLE,
                    title="Domain (<mode> minus <mode>-no-domain)",
                    table=domains,
                )
            )
        compared = comparison_table(rows, compared_pairs(run.manifest), comparisons)
        if compared is not None:
            tables.append(
                NamedTable(
                    key=COMPARISON_TABLE, title="Comparisons (variant minus vs)", table=compared
                )
            )
        refine = refine_table(stored_refine_counts(run.manifest))
        if refine is not None:
            tables.append(NamedTable(key="refine", title="Refine pass", table=refine))
        naturalize = naturalize_table(stored_naturalize_counts(run.manifest))
        if naturalize is not None:
            tables.append(NamedTable(key="naturalize", title="Naturalize pass", table=naturalize))
        tables += _speed_tables(run.path, run.manifest)
        tables += _other_comparison_tables(comparisons)
        tokens = _token_table(rows)
        if tokens is not None:
            tables.append(NamedTable(key="tokens", title="Token usage", table=tokens))
        has_ablation = any(
            r.mode == Mode.FULL.value or r.mode.startswith("full-minus-") for r in rows
        )
        return RunDetail(
            info=_info(run, runs),
            tables=tables,
            missing_for_contribution=missing if has_ablation else [],
            significance=run.manifest.get("significance"),
            manifest=run.manifest,
        )

    def list_items(
        self, run_id: str, pair: str | None = None, offset: int = 0, limit: int = 50
    ) -> ItemPage:
        runs = self._discover()
        source = _items_source(_find(runs, run_id), runs)
        results = _load_results(source.path / RESULTS)
        by_item: dict[str, list[ItemResult]] = defaultdict(list)
        for result in results:
            by_item[result.item_id].append(result)
        pairs = sorted({r.pair for r in results})
        modes = list(dict.fromkeys(r.mode for r in results))
        groups = [g for g in by_item.values() if pair is None or g[0].pair == pair]
        page = groups[offset : offset + limit]
        rows = [
            ItemRow(
                item_id=g[0].item_id,
                pair=g[0].pair,
                doc_id=g[0].doc_id,
                source=g[0].source,
                sentence_chrf={r.mode: _sentence_chrf(r) for r in g},
            )
            for g in page
        ]
        return ItemPage(
            run_id=run_id,
            items_run_id=source.id,
            pairs=pairs,
            modes=modes,
            total=len(groups),
            offset=offset,
            limit=limit,
            rows=rows,
        )

    def get_item(self, run_id: str, item_id: str) -> ItemDetail:
        runs = self._discover()
        source = _items_source(_find(runs, run_id), runs)
        group = [r for r in _load_results(source.path / RESULTS) if r.item_id == item_id]
        if not group:
            raise RunNotFoundError(f"No item {item_id!r} in run {run_id!r}")
        first = group[0]
        return ItemDetail(
            run_id=run_id,
            items_run_id=source.id,
            item_id=item_id,
            pair=first.pair,
            doc_id=first.doc_id,
            source=first.source,
            reference=first.reference,
            outputs=[
                ModeOutput(
                    mode=r.mode,
                    hypothesis=r.hypothesis,
                    sentence_chrf=_sentence_chrf(r),
                    terms=r.expected_terms.model_dump(),
                    memory_matches=r.memory_matches,
                    warnings=r.result.warnings if r.result else [],
                    error=r.error,
                )
                for r in group
            ],
        )


def _find(runs: Mapping[str, _Run], run_id: str) -> _Run:
    try:
        return runs[run_id]
    except KeyError:
        raise RunNotFoundError(f"No eval run {run_id!r}") from None


def _items_source(run: _Run, runs: Mapping[str, _Run]) -> _Run:
    twin = _twin_with_results(run, runs)
    if twin is None:
        raise RunNotFoundError(f"Run {run.id!r} has no per-item results ({RESULTS})")
    return twin


def _twin_with_results(run: _Run, runs: Mapping[str, _Run]) -> _Run | None:
    """The run itself if it has results.jsonl, else a run with the same start and dataset."""
    if (run.path / RESULTS).is_file():
        return run
    key = (run.manifest.get("started_at"), run.manifest.get("dataset_sha256"))
    if None in key:
        return None
    for other in runs.values():
        same = (other.manifest.get("started_at"), other.manifest.get("dataset_sha256")) == key
        if same and (other.path / RESULTS).is_file():
            return other
    return None


def review_note(manifest: Mapping[str, Any]) -> ReviewNote:
    """What the run's test set review status allows one to claim about its scores."""
    if manifest.get("origins") == ["synthetic"]:
        return ReviewNote(
            level="synthetic",
            text="Synthetic smoke set: shows the pipeline runs end to end, not translation "
            "quality. References were written for testing, not reviewed by a native speaker.",
        )
    known = DATASET_REVIEWS.get(manifest.get("dataset_version") or "")
    if known is not None:
        level, text = known
        return ReviewNote(level=level, text=text)
    counts: dict[str, int] = manifest.get("review_status") or {}
    pending = counts.get("pending", 0)
    if pending:
        total = manifest.get("items") or sum(counts.values())
        return ReviewNote(
            level="pending",
            text=f"Native review pending for {pending} of {total} items: references and "
            "expected terms are not yet confirmed by a native speaker; treat the numbers as "
            "preliminary.",
        )
    if counts:
        listed = ", ".join(f"{count} {status}" for status, count in sorted(counts.items()))
        return ReviewNote(
            level="unknown",
            text=f"Reviewed items: {listed}. Reviewer type not recorded: do not assume a "
            "native-speaker review.",
        )
    return ReviewNote(level="unknown", text="Review status not recorded for this test set.")


def _info(run: _Run, runs: Mapping[str, _Run]) -> RunInfo:
    manifest = run.manifest
    models = [manifest["llm_model"]] if manifest.get("llm_model") else []
    models += [m for m in (manifest.get("llm_models") or {}) if m not in models]
    modes = list(manifest.get("modes") or [r.mode for r in _summary_rows(manifest)])
    twin = _twin_with_results(run, runs)
    return RunInfo(
        id=run.id,
        started_at=manifest.get("started_at"),
        experiment=manifest.get("experiment"),
        dataset=manifest.get("dataset"),
        dataset_version=manifest.get("dataset_version"),
        items=manifest.get("items"),
        models=models,
        modes=list(dict.fromkeys(modes)),
        review=review_note(manifest),
        items_run_id=twin.id if twin else None,
    )


def _summary_rows(manifest: Mapping[str, Any]) -> list[SummaryRow]:
    rows = []
    for raw in manifest.get("summary") or []:
        try:
            rows.append(SummaryRow.model_validate(raw))
        except ValidationError:
            continue  # an older or foreign row shape; the rest still render
    return without_shared_times(rows, manifest)


def _comparisons(run_dir: Path) -> list[Comparison]:
    path = run_dir / COMPARISONS
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        raw = data.get("comparisons", []) if isinstance(data, dict) else data  # older: a list
        return [Comparison.model_validate(c) for c in raw]
    except (OSError, ValueError) as exc:  # ValidationError is a ValueError
        logger.warning("Ignoring unreadable %s: %s", path.name, type(exc).__name__)
        return []


def _scores(run_dir: Path) -> list[ScoreInterval]:
    """Per-mode score intervals from comparisons.json; none in runs written before PAR-109."""
    path = run_dir / COMPARISONS
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        raw = data.get("scores", []) if isinstance(data, dict) else []
        return [ScoreInterval.model_validate(s) for s in raw]
    except (OSError, ValueError) as exc:  # ValidationError is a ValueError
        logger.warning("Ignoring unreadable scores in %s: %s", path.name, type(exc).__name__)
        return []


def _speed_tables(run_dir: Path, manifest: Mapping[str, Any]) -> list[NamedTable]:
    """The run's speed and stage tables (PAR-229), as summary.md shows them; none before."""
    try:
        speed = read_speed(run_dir, manifest)
    except (OSError, ValueError) as exc:  # ValidationError is a ValueError
        logger.warning("Ignoring unreadable %s: %s", SPEED_FILE, type(exc).__name__)
        return []
    if speed is None:
        return []
    tables = []
    table = speed_table(speed.rows)
    if table is not None:
        tables.append(NamedTable(key="speed", title="Speed", table=table))
    stages = stage_table(speed.rows)
    if stages is not None:
        tables.append(
            NamedTable(key="stages", title="Milliseconds per segment by stage", table=stages)
        )
    return tables


def _other_comparison_tables(comparisons: list[Comparison]) -> list[NamedTable]:
    """Comparisons from experiments with their own table (e.g. write-back), generically."""
    standard = {DIFFERENCE_TABLE, CONTRIBUTION_TABLE, MODEL_TABLE, DOMAIN_TABLE, COMPARISON_TABLE}
    grouped: dict[str, list[Comparison]] = defaultdict(list)
    for c in comparisons:
        if c.table not in standard:
            grouped[c.table].append(c)
    tables = []
    for name, items in grouped.items():
        header = ["Pair", "Mode", "vs", "Metric", "Δ [95% interval]", "p (adjusted)", "Paired N"]
        table = Table(header)
        for c in items:
            # Term accuracy differences are stored in percentage points already.
            pattern = "{:+.1f}" if c.metric == "chrf" else "{:+.0f}"
            low, high = pattern.format(c.ci_low), pattern.format(c.ci_high)
            marker = " *" if c.significant else ""
            p = "<0.001" if c.p_adjusted < 0.001 else f"{c.p_adjusted:.3f}"
            table.rows.append(
                [
                    c.pair,
                    c.mode,
                    c.baseline,
                    "chrF" if c.metric == "chrf" else "Term acc. (pp)",
                    f"{pattern.format(c.delta)} [{low}, {high}]{marker}",
                    p,
                    str(c.n_paired),
                ]
            )
        tables.append(NamedTable(key=name, title=f"Comparison: {name}", table=table))
    return tables


def _token_table(rows: list[SummaryRow]) -> Table | None:
    """Input tokens per mode (PAR-50); None for runs that did not record them."""
    if not any(r.input_tokens for r in rows):
        return None
    table = Table(["Pair", "Mode", "Input tokens", "Read from cache", "Written to cache"])
    for r in rows:
        table.rows.append(
            [
                r.pair,
                r.mode,
                f"{r.input_tokens:,}",
                f"{r.cache_read_input_tokens:,}",
                f"{r.cache_creation_input_tokens:,}",
            ]
        )
    return table


def _sentence_chrf(result: ItemResult) -> float | None:
    """chrF of this one output: sentence level, not comparable with a corpus score."""
    if result.hypothesis is None:
        return None
    return chrf([result.hypothesis], [result.reference])


def _load_results(path: Path) -> list[ItemResult]:
    stat = path.stat()
    return list(_load_results_cached(path, stat.st_mtime_ns, stat.st_size))


@lru_cache(maxsize=4)
def _load_results_cached(path: Path, mtime_ns: int, size: int) -> tuple[ItemResult, ...]:
    """Parsed results.jsonl, cached until the file changes (it can be tens of MB)."""
    with path.open(encoding="utf-8") as handle:
        return tuple(ItemResult.model_validate_json(line) for line in handle if line.strip())
