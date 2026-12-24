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

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from parlance.eval.consistency import render_consistency
from parlance.eval.dataset_reviews import DATASET_REVIEWS
from parlance.eval.flagging import (
    BAD_CHRF_BELOW,
    FlagRow,
    QualityCoverage,
    flagging_rows,
    quality_coverage,
    render_flagging,
)
from parlance.eval.runner import ItemResult
from parlance.eval.significance import (
    Comparison,
    ScoreInterval,
    SignificanceConfig,
    compare_all,
    score_intervals,
)
from parlance.eval.speed import SpeedRow, speed_report, speed_table, stage_table, write_speed
from parlance.eval.tables import (
    CONTRIBUTION_TABLE,
    DIFFERENCE_TABLE,
    DOMAIN_TABLE,
    MODEL_TABLE,
    SIGNIFICANCE_HEADER,
    NaturalizeCounts,
    RefineCounts,
    SummaryRow,
    Table,
    comparison_requests,
    comparison_table,
    contribution_table,
    difference_table,
    domain_table,
    is_ablation_mode,
    model_table,
    naturalize_counts,
    naturalize_table,
    refine_counts,
    refine_table,
    score_table,
    summarize,
    summary_table,
    without_shared_times,
)
from parlance.models import Mode

# The tables moved to tables.py (PAR-147); importing them from here still works.
__all__ = [
    "CONTRIBUTION_TABLE",
    "DIFFERENCE_TABLE",
    "DOMAIN_TABLE",
    "MODEL_TABLE",
    "SIGNIFICANCE_HEADER",
    "SMALL_SAMPLE",
    "SummaryRow",
    "Table",
    "comparison_requests",
    "contribution_table",
    "difference_table",
    "domain_table",
    "markdown_table",
    "model_table",
    "render_comparisons",
    "render_contributions",
    "render_domain_comparison",
    "render_model_comparison",
    "render_naturalize",
    "render_refine",
    "render_score_intervals",
    "render_summary",
    "score_table",
    "summarize",
    "summary_table",
    "write_run",
]

# Below this many paired items, intervals are wide and p-values unstable.
SMALL_SAMPLE = 50


def markdown_table(table: Table) -> list[str]:
    return [
        "| " + " | ".join(table.header) + " |",
        "|" + "---|" * len(table.header),
        *("| " + " | ".join(cells) + " |" for cells in table.rows),
    ]


def render_summary(
    rows: list[SummaryRow],
    manifest: dict[str, Any],
    comparisons: Sequence[Comparison] = (),
    flagging: Sequence[FlagRow] = (),
    coverage: Sequence[QualityCoverage] = (),
    *,
    scores: Sequence[ScoreInterval] = (),
    speed: Sequence[SpeedRow] = (),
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
    lines += render_comparisons(rows, compared_pairs(manifest), comparisons)
    lines += render_refine(stored_refine_counts(manifest))
    lines += render_naturalize(stored_naturalize_counts(manifest))
    lines += render_speed(speed, manifest)
    lines += render_consistency(manifest.get("consistency") or [])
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


def _subset_line(subset: dict[str, Any] | None) -> list[str]:
    """Header line naming a smaller fixed test set, so it is never taken for the full one."""
    if not subset:
        return []
    record = "subsets.json"
    if subset.get("split"):
        record = "split.json"
        name = subset["name"].replace("_", "-")
        line = (
            f"- **{name.capitalize()} set**: {subset['items']} of the {subset['of']} items in "
            f"`{subset['source']}` (seed {subset['seed']})"
            + (f"; {subset['note']}" if subset.get("note") else "")
            + ". Use the full set for published numbers."
        )
    else:
        line = (
            f"- Subset **{subset['name'].upper()}**: {subset['items']} of the {subset['of']} "
            f"items in `{subset['source']}` (seed {subset['seed']}). It shows only larger "
            "differences than the full set; use the full set for published numbers."
        )
    if not subset.get("matches_record"):
        line += f" **The file differs from what {record} records; regenerate it.**"
    return [line]


def _run_line(manifest: dict[str, Any]) -> list[str]:
    """Concurrency, rate-limit retries (PAR-53, PAR-54) and shared answers (PAR-239); none
    for older manifests."""
    if "concurrency" not in manifest:
        return []
    retries = manifest.get("rate_limit_retries", 0)
    return [
        f"- Concurrency: {manifest['concurrency']} model calls at a time; "
        f"{retries} rate-limit {'retry' if retries == 1 else 'retries'}",
        *(
            [
                "- **Shared answers** (`--share-answers`): each distinct prompt was sent once, "
                "so latency and times are left out (–). Each variant's cost still counts every "
                "answer it used."
            ]
            if manifest.get("share_answers")
            else []
        ),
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


def _render_differences(
    rows: list[SummaryRow], baseline: str, comparisons: Sequence[Comparison] = ()
) -> list[str]:
    """Per pair: each other mode minus the baseline mode on the same model."""
    table = difference_table(rows, baseline, comparisons)
    if table is None:
        return []
    return ["", f"## Difference vs `{baseline}`", "", *markdown_table(table)]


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
    if not any(is_ablation_mode(r.mode) for r in rows):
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


def compared_pairs(manifest: dict[str, Any]) -> list[tuple[str, str]]:
    """The (variant, baseline) pairs of the comparison table (`eval --compare`, PAR-168)."""
    return [(mode, base) for mode, base in manifest.get("compare") or []]


def stored_refine_counts(manifest: dict[str, Any]) -> list[RefineCounts]:
    return [RefineCounts.model_validate(c) for c in manifest.get("refine_counts") or []]


def stored_naturalize_counts(manifest: dict[str, Any]) -> list[NaturalizeCounts]:
    return [NaturalizeCounts.model_validate(c) for c in manifest.get("naturalize_counts") or []]


def render_comparisons(
    rows: list[SummaryRow],
    compare: Sequence[Sequence[str]],
    comparisons: Sequence[Comparison] = (),
) -> list[str]:
    """Per pair: each requested variant minus its baseline (`--compare A:B`, PAR-168)."""
    table = comparison_table(rows, compare, comparisons)
    if table is None:
        return []
    return [
        "",
        "## Comparisons (variant minus `vs`)",
        "",
        *markdown_table(table),
        "",
        "Pairs from `--compare A:B`, plus each `refine`, `naturalize`, `language_pack`, "
        "`genre_conventions`, `genre_rewrite` or `locale_formatting` variant against the same "
        "features without it. Δ Cost and "
        "Δ Avg latency are per segment, over each variant's own successful items as in the main "
        "table (latency is model time: draft, critic, refine and naturalize calls, not the "
        "quality estimate; cost covers every call, the quality estimate included); a positive "
        "value is what the variant adds. Errored items are excluded.",
    ]


def render_refine(counts: Sequence[RefineCounts]) -> list[str]:
    """What the refine pass did per pair and variant (PAR-168)."""
    table = refine_table(counts)
    if table is None:
        return []
    return [
        "",
        "## Refine pass (MQM critique, then fix the flagged spans)",
        "",
        *markdown_table(table),
        "",
        "Sent to critic = segments critiqued. Errors and Severity count the critic's kept "
        "annotations. Segments changed = drafts the refiner replaced. Fallbacks = items where "
        "the pass kept the draft (critique failed or unusable, refine failed or lost the "
        "numbering, or the draft lost its own). Needs review: the draft's count is known only "
        "with scope `needs_review`, which decides the draft first; without a quality estimate "
        "every segment without a hard rule has the no-signal confidence (0.5), below the "
        "default threshold, so both counts are near 100% and say little.",
    ]


def render_naturalize(counts: Sequence[NaturalizeCounts]) -> list[str]:
    """What the naturalize pass did per pair and variant (PAR-220)."""
    table = naturalize_table(counts)
    if table is None:
        return []
    return [
        "",
        "## Naturalize pass (rewrite to read natively, kept only if the checks still pass)",
        "",
        *markdown_table(table),
        "",
        "Sent = segments sent to the rewrite. Rewritten = segments the model returned changed; "
        "the guard judged each. Accepted = rewrites kept; Rejected = rewrites refused, whose "
        "segments keep the draft. Acceptance rate = accepted / rewritten (– when nothing was "
        "rewritten). Rejection reasons = rejected rewrites per reason, most frequent first: the "
        "name of a gate that fails on the rewrite with evidence the draft did not have "
        "(`negation` also when the rewrite adds or drops a negation), `length` (far shorter or "
        "longer than the draft), `terms` (an expected term the draft had is lost), `forbidden` "
        "(a forbidden variant the draft did not use), `guard_error` (a check failed) or "
        "`document:<gate>` / `document:terms` (the kept rewrites together made the whole text "
        "worse, so all were dropped), `meaning:added` / `meaning:dropped` / `meaning:changed` "
        "(the meaning check found the rewrite says something the source does not, and the "
        "draft did not), `meaning:neighbour` (next to such a rewrite, so kept with it) or "
        "`meaning_check_error` (the check failed); a rewrite with two reasons counts in both. "
        "Fallbacks = items where the pass kept every draft because the rewrite or the meaning "
        "check failed, lost its numbering, returned an empty or merged segment or was skipped "
        "(not the same as nothing to change). Rewrite cost = the rewrite calls only; "
        "Meaning-checked = rewrites the guard accepted and the meaning check judged, and its "
        "cost (both already in the main table's cost); "
        '"unknown" = some calls had no price.',
    ]


def render_speed(rows: Sequence[SpeedRow], manifest: dict[str, Any]) -> list[str]:
    """How long the run took per item, segment and document, and by stage (PAR-229)."""
    table = speed_table(rows)
    if table is None:
        return []
    machine = manifest.get("machine") or {}
    where = ", ".join(
        str(value)
        for value in (
            machine.get("os"),
            machine.get("cpu_count") and f"{machine['cpu_count']} CPUs",
        )
        if value
    )
    lines = [
        "",
        "## Speed",
        "",
        *markdown_table(table),
        "",
        "Item ms = an item's wall-clock time end to end (its document's context step when it "
        "ran it, the translation and every check), without rate-limited attempts and backoff "
        "waits (Retries). Segment ms = item time over its segments. Model ms = the draft, "
        "critique, refine and naturalize calls only. Document ms = the summed item times of a "
        "document (compute time: with concurrency the items overlap). p50 and p95 are over items. "
        f"Measured at concurrency {manifest.get('concurrency', '–')}"
        + (f" on {where}" if where else "")
        + "; numbers from other machines or concurrency do not compare. Full numbers: "
        "`speed.json`.",
    ]
    stages = stage_table(rows)
    if stages is not None:
        lines += [
            "",
            "Milliseconds per segment by stage (retrieve = segment, glossary, memory and prompt "
            "build; naturalize = the rewrite call; check = terms, facts and output checks and "
            "the naturalize guard):",
            "",
            *markdown_table(stages),
        ]
    return lines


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
    rows = without_shared_times(summarize(results), manifest)
    speed = speed_report(results, manifest)
    write_speed(out_dir, speed)
    compare = compared_pairs(manifest)
    comparisons = compare_all(results, comparison_requests(rows, compare), significance)
    scores = score_intervals(results, significance)
    flagging = flagging_rows(results)
    coverage = quality_coverage(results)
    manifest = {
        **manifest,
        "significance": significance.to_manifest(),
        "summary": [row.model_dump() for row in rows],
    }
    counts = refine_counts(results)
    if counts:  # what the refine pass did (PAR-168); absent for runs without it
        manifest["refine_counts"] = [c.model_dump() for c in counts]
    natural = naturalize_counts(results)
    if natural:  # what the naturalize pass did (PAR-220); absent for runs without it
        manifest["naturalize_counts"] = [c.model_dump() for c in natural]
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
        render_summary(
            rows, manifest, comparisons, flagging, coverage, scores=scores, speed=speed.rows
        ),
        encoding="utf-8",
    )
    return rows
