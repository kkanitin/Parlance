"""How long a run took and what its translations cost, per variant and direction (PAR-229).

`speed.json` holds the run's speed numbers next to its other outputs; `experiments
record` stores them with the scores and `eval-compare` compares two runs' numbers.
Numbers only, never text. Speed belongs to the run, not to the scoring method (PAR-188):
nothing here feeds a scorecard or the overall score.

Definitions (over an item's successful translation; errored items are left out):

- **Item time** is the item's end to end wall-clock time: its document's context step
  when it ran it, the translation and every check. Rate-limited attempts and backoff
  waits are not in it; they are `retry_ms`.
- **Per segment** divides an item's numbers by its segments: one call translates all
  of an item's segments, so a per-segment latency is the item's time over its segments.
  The p50 and p95 are taken over items.
- **Model time** is `TranslationResult.latency_ms`: the draft, critique, refine and
  naturalize calls only. Older runs have only this, so it is shown for every run.
- **Document time** is the sum of the item times of one document (one doc id and
  direction), over documents whose items all translated. It is compute time: with
  ``--concurrency`` above 1 the items overlap, so a document finishes sooner.
- **Stage time per segment** is the stages' total milliseconds over the timed items,
  divided by their segments; `document_context` is the summary and defined-terms step.
- **Model calls per segment**: every model request (draft, critique, refine, naturalize,
  quality estimate, and the document context calls on the item charged with them).
- **Cost** is the translation's, every call included; the judge's cost is the
  scorecard's (`eval-score`), never mixed in.
- **Shared answers** (`eval --share-answers`, PAR-239) take no time, so such a run has no
  times: every time above is None (its cost and calls still count each answer used).
"""

import os
import platform
import shutil
import subprocess
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
from pydantic import BaseModel, Field

if TYPE_CHECKING:  # both load the pipeline; `experiments` reads speed.json without it
    from parlance.eval.runner import ItemResult
    from parlance.eval.tables import Table

SPEED_FILE = "speed.json"
SPEED_VERSION = 1
DOCUMENT_CONTEXT_STAGE = "document_context"
# The order stages are shown in; a stage a run never ran is left out.
STAGE_ORDER = (
    DOCUMENT_CONTEXT_STAGE,
    "retrieve",
    "translate",
    "critique",
    "refine",
    "naturalize",
    "quality",
    "check",
)


class SpeedRow(BaseModel):
    """One variant in one direction: its speed and translation cost."""

    variant: str
    pair: str
    items: int
    translated: int  # items with a translation; every number below is over these
    segments: int
    timed: int  # translated items with an end to end time (0 in runs before PAR-229)
    item_ms_p50: float | None = None
    item_ms_p95: float | None = None
    segment_ms_p50: float | None = None
    segment_ms_p95: float | None = None
    model_ms_per_segment_p50: float | None = None
    model_ms_per_segment_p95: float | None = None
    documents: int = 0
    document_ms_mean: float | None = None
    document_ms_p95: float | None = None
    stage_ms_per_segment: dict[str, float] | None = None
    model_calls_per_segment: float | None = None
    input_tokens_per_segment: float | None = None
    output_tokens_per_segment: float | None = None
    cost_usd: float | None = None
    cost_usd_per_segment: float | None = None
    cost_usd_per_1k_segments: float | None = None
    pricing: list[str] = Field(default_factory=list)  # where the costs came from
    rate_limit_retries: int = 0
    retry_ms: float = 0.0


# What a run with shared answers did not measure (`untimed`).
TIME_FIELDS = (
    "item_ms_p50",
    "item_ms_p95",
    "segment_ms_p50",
    "segment_ms_p95",
    "model_ms_per_segment_p50",
    "model_ms_per_segment_p95",
    "document_ms_mean",
    "document_ms_p95",
    "stage_ms_per_segment",
)


class SpeedReport(BaseModel):
    """`speed.json`: the conditions the run was measured under and a row per variant
    and direction."""

    version: int = SPEED_VERSION
    concurrency: int | None = None
    machine: dict[str, Any] | None = None
    share_answers: bool = False  # `eval --share-answers`: the rows have no times
    rows: list[SpeedRow]


def percentile(values: Sequence[float], q: float) -> float | None:
    """The ``q``-th percentile (linear interpolation); None for no values."""
    if not values:
        return None
    return round(float(np.percentile(values, q)), 3)


def _per(total: float, count: int) -> float | None:
    return round(total / count, 6) if count else None


def speed_row(variant: str, pair: str, results: Sequence["ItemResult"]) -> SpeedRow:
    """The speed numbers of one variant's items in one direction."""
    done = [r for r in results if r.result is not None]
    segments = sum(r.result.segments for r in done if r.result is not None)
    timed = [
        r for r in done if r.elapsed_ms is not None and r.result and r.result.timings is not None
    ]
    timed_segments = sum(r.result.segments for r in timed if r.result is not None)
    costs = [
        r.result.usage.cost_usd for r in done if r.result and r.result.usage.cost_usd is not None
    ]
    cost = sum(costs) if costs else None
    row = SpeedRow(
        variant=variant,
        pair=pair,
        items=len(results),
        translated=len(done),
        segments=segments,
        timed=len(timed),
        model_ms_per_segment_p50=percentile(_model_per_segment(done), 50),
        model_ms_per_segment_p95=percentile(_model_per_segment(done), 95),
        input_tokens_per_segment=_per(
            sum(r.result.usage.input_tokens for r in done if r.result), segments
        ),
        output_tokens_per_segment=_per(
            sum(r.result.usage.output_tokens for r in done if r.result), segments
        ),
        cost_usd=None if cost is None else round(cost, 6),
        cost_usd_per_segment=None if cost is None else _per(cost, segments),
        cost_usd_per_1k_segments=None if cost is None else _per(cost * 1000, segments),
        pricing=sorted(
            {r.result.usage.pricing for r in done if r.result and r.result.usage.pricing}
        ),
        rate_limit_retries=sum(r.rate_limit_retries for r in results),
        retry_ms=round(sum(r.retry_ms for r in results), 3),
    )
    if not timed:
        return row
    item_ms = [r.elapsed_ms for r in timed if r.elapsed_ms is not None]
    per_segment = [
        r.elapsed_ms / r.result.segments
        for r in timed
        if r.elapsed_ms is not None and r.result and r.result.segments
    ]
    documents = _document_times(results)
    return row.model_copy(
        update={
            "item_ms_p50": percentile(item_ms, 50),
            "item_ms_p95": percentile(item_ms, 95),
            "segment_ms_p50": percentile(per_segment, 50),
            "segment_ms_p95": percentile(per_segment, 95),
            "documents": len(documents),
            "document_ms_mean": round(sum(documents) / len(documents), 3) if documents else None,
            "document_ms_p95": percentile(documents, 95),
            "stage_ms_per_segment": _stages_per_segment(timed, timed_segments),
            "model_calls_per_segment": _per(
                sum(
                    r.result.timings.model_calls + r.document_context_calls
                    for r in timed
                    if r.result and r.result.timings
                ),
                timed_segments,
            ),
        }
    )


def _model_per_segment(done: Sequence["ItemResult"]) -> list[float]:
    return [r.result.latency_ms / r.result.segments for r in done if r.result and r.result.segments]


def _document_times(results: Sequence["ItemResult"]) -> list[float]:
    """Each document's summed item times, for documents whose items all have one."""
    by_document: dict[str, list[float | None]] = defaultdict(list)
    for r in results:
        timed = r.result is not None and r.elapsed_ms is not None
        by_document[r.doc_id].append(r.elapsed_ms if timed else None)
    return [
        round(sum(t for t in times if t is not None), 3)
        for times in by_document.values()
        if all(t is not None for t in times)
    ]


def _stages_per_segment(timed: Sequence["ItemResult"], segments: int) -> dict[str, float] | None:
    if not segments:
        return None
    totals: dict[str, float] = defaultdict(float)
    for r in timed:
        if r.document_context_ms:
            totals[DOCUMENT_CONTEXT_STAGE] += r.document_context_ms
        if r.result is not None and r.result.timings is not None:
            for stage, ms in r.result.timings.stages_ms.items():
                totals[stage] += ms
    return {stage: round(totals[stage] / segments, 3) for stage in STAGE_ORDER if stage in totals}


def speed_rows(results: Sequence["ItemResult"]) -> list[SpeedRow]:
    """One row per variant and direction, in the order the results first name them."""
    groups: dict[tuple[str, str], list[ItemResult]] = {}
    for r in results:
        if r.unsupported:  # the translator does not offer the direction (PAR-203)
            continue
        groups.setdefault((r.mode, r.pair), []).append(r)
    return [speed_row(variant, pair, rows) for (variant, pair), rows in groups.items()]


def untimed(report: SpeedReport) -> SpeedReport:
    """``report`` of a run with shared answers: no times, since a shared answer takes none
    and a variant with more calls would look faster. Calls, tokens and cost stay."""
    no_times = {**dict.fromkeys(TIME_FIELDS), "timed": 0, "documents": 0}
    rows = [row.model_copy(update=no_times) for row in report.rows]
    return report.model_copy(update={"share_answers": True, "rows": rows})


def speed_report(results: Sequence["ItemResult"], manifest: Mapping[str, Any]) -> SpeedReport:
    """The run's `speed.json`: its rows and the conditions recorded in its manifest."""
    report = SpeedReport(
        concurrency=manifest.get("concurrency"),
        machine=manifest.get("machine"),
        rows=speed_rows(results),
    )
    return untimed(report) if manifest.get("share_answers") else report


def write_speed(run_dir: Path, report: SpeedReport) -> Path:
    path = run_dir / SPEED_FILE
    path.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return path


def read_speed(run_dir: Path, manifest: Mapping[str, Any] | None = None) -> SpeedReport | None:
    """The run's `speed.json`; None for a run written before PAR-229.

    With the run's ``manifest``, the times of a run with shared answers are left out even
    when its file, written before `untimed`, has them.
    """
    path = run_dir / SPEED_FILE
    if not path.is_file():
        return None
    report = SpeedReport.model_validate_json(path.read_text(encoding="utf-8"))
    return untimed(report) if manifest and manifest.get("share_answers") else report


def run_speed(run_dir: Path, manifest: Mapping[str, Any]) -> SpeedReport | None:
    """The run's speed: its speed.json, else rebuilt from results.jsonl; None without both."""
    stored = read_speed(run_dir, manifest)
    if stored is not None:
        return stored
    results_file = run_dir / "results.jsonl"
    if not results_file.is_file():
        return None
    from parlance.eval.runner import ItemResult  # noqa: PLC0415 - loads the pipeline

    with results_file.open(encoding="utf-8") as handle:
        results = [ItemResult.model_validate_json(line) for line in handle if line.strip()]
    return speed_report(results, manifest)


def describe_machine(machine: Mapping[str, Any] | None) -> str | None:
    """One line for a manifest's `machine`, e.g. "Linux-6.8-x86_64, 16 CPUs, 62.8 GB"."""
    if not machine:
        return None
    parts = [
        machine.get("os"),
        f"{machine['cpu_count']} CPUs" if machine.get("cpu_count") else None,
        f"{machine['memory_gb']} GB" if machine.get("memory_gb") else None,
        ", ".join(machine.get("gpu") or []) or None,
    ]
    return ", ".join(str(part) for part in parts if part)[:128] or None


def machine_info() -> dict[str, Any]:
    """The machine the run's client ran on, for its manifest.

    A local model's server may be another machine: its endpoint and weights are in the
    manifest's `llm_models`. Memory and GPU are None when they cannot be read.
    """
    return {
        "os": platform.platform(),
        "architecture": platform.machine(),
        "processor": platform.processor() or None,
        "cpu_count": os.cpu_count(),
        "memory_gb": _memory_gb(),
        "gpu": _gpu(),
    }


def _memory_gb() -> float | None:
    try:
        import psutil  # type: ignore[import-untyped]  # noqa: PLC0415 - optional
    except ImportError:
        return None
    return round(float(psutil.virtual_memory().total) / 2**30, 1)


def _gpu() -> list[str] | None:
    """NVIDIA GPU names from `nvidia-smi`; None without it."""
    command = shutil.which("nvidia-smi")
    if command is None:
        return None
    try:
        out = subprocess.run(  # noqa: S603 - fixed arguments, a found executable
            [command, "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return [line.strip() for line in out.splitlines() if line.strip()] or None


def _ms(value: float | None) -> str:
    if value is None:
        return "–"
    return f"{value:,.0f}" if value >= 10 else f"{value:.1f}"


def _number(value: float | None, pattern: str) -> str:
    return "–" if value is None else pattern.format(value)


def speed_table(rows: Sequence[SpeedRow]) -> "Table | None":
    """summary.md's speed table; None when no row has a translation."""
    from parlance.eval.tables import Table  # noqa: PLC0415 - loads the pipeline

    if not any(r.translated for r in rows):
        return None
    table = Table(
        [
            "Pair",
            "Mode",
            "Item ms p50 / p95",
            "Segment ms p50 / p95",
            "Model ms / segment p50",
            "Document ms mean",
            "Calls / segment",
            "Tokens in / out per segment",
            "Cost / 1k segments (USD)",
            "Retries (ms)",
        ]
    )
    for r in rows:
        table.rows.append(
            [
                r.pair,
                r.variant,
                f"{_ms(r.item_ms_p50)} / {_ms(r.item_ms_p95)}",
                f"{_ms(r.segment_ms_p50)} / {_ms(r.segment_ms_p95)}",
                _ms(r.model_ms_per_segment_p50),
                _ms(r.document_ms_mean),
                _number(r.model_calls_per_segment, "{:.2f}"),
                f"{_number(r.input_tokens_per_segment, '{:,.0f}')} / "
                f"{_number(r.output_tokens_per_segment, '{:,.0f}')}",
                _number(r.cost_usd_per_1k_segments, "{:.3f}"),
                f"{r.rate_limit_retries} ({_ms(r.retry_ms)})",
            ]
        )
    return table


def stage_table(rows: Sequence[SpeedRow]) -> "Table | None":
    """Milliseconds per segment by stage; None when no row has stage timings."""
    from parlance.eval.tables import Table  # noqa: PLC0415 - loads the pipeline

    timed = [r for r in rows if r.stage_ms_per_segment]
    if not timed:
        return None
    stages = [s for s in STAGE_ORDER if any(s in (r.stage_ms_per_segment or {}) for r in timed)]
    table = Table(["Pair", "Mode", *stages])
    for r in timed:
        per = r.stage_ms_per_segment or {}
        table.rows.append([r.pair, r.variant, *(_ms(per.get(stage)) for stage in stages)])
    return table
