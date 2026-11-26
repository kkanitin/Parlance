"""Fact check of existing translations, one pair or a batch (PAR-161).

The batch reads the terminology QA pairs format (`terminology_qa.batch_file`), so a
test set with a ``reference`` column is checked as is. No glossary, database or model.
"""

from collections import Counter
from collections.abc import Sequence
from typing import get_args

from pydantic import BaseModel, Field

from parlance.fact_check.check import FactReport, IssueKind, check_facts
from parlance.models import LangPair
from parlance.profiles import get_profile
from parlance.terminology_qa.check import TerminologyQaRequest

TOP_PAIRS = 50  # pairs listed in summary.md; results.jsonl has every pair
ISSUE_KINDS: tuple[IssueKind, ...] = get_args(IssueKind)


class FactPairResult(BaseModel):
    """The fact check of one pair."""

    id: str | None = None
    lang_pair: str  # e.g. "en-GB->th-TH", as terminology QA writes it
    report: FactReport


class FactDirectionSummary(BaseModel):
    lang_pair: str
    pairs: int
    pairs_with_issues: int


class FactBatchSummary(BaseModel):
    """What a batch of pairs adds up to."""

    pairs: int
    pairs_with_facts: int  # pairs whose source has at least one number, amount, ID or date
    pairs_with_issues: int
    issues: dict[str, int] = Field(default_factory=dict)  # per issue kind, every kind listed
    directions: list[FactDirectionSummary] = Field(default_factory=list)


def check_pair(request: TerminologyQaRequest) -> FactPairResult:
    """Check one pair; an unknown language raises `UnknownLanguageError` (a ValueError)."""
    source = get_profile(request.source_lang)
    target = get_profile(request.target_lang)
    pair = LangPair(
        source_lang=source.code,
        target_lang=target.code,
        source_locale=request.source_locale or source.default_locale,
        target_locale=request.target_locale or target.default_locale,
    )
    return FactPairResult(
        id=request.id,
        lang_pair=str(pair),
        report=check_facts(request.source_text, request.target_text, source, target),
    )


def summarize(results: Sequence[FactPairResult]) -> FactBatchSummary:
    kinds: Counter[str] = Counter(
        issue.kind for result in results for issue in result.report.issues
    )
    by_direction: dict[str, list[FactPairResult]] = {}
    for result in results:
        by_direction.setdefault(result.lang_pair, []).append(result)
    return FactBatchSummary(
        pairs=len(results),
        pairs_with_facts=sum(1 for r in results if r.report.source_facts),
        pairs_with_issues=sum(1 for r in results if not r.report.ok),
        issues={kind: kinds[kind] for kind in ISSUE_KINDS},
        directions=[
            FactDirectionSummary(
                lang_pair=lang_pair,
                pairs=len(items),
                pairs_with_issues=sum(1 for r in items if not r.report.ok),
            )
            for lang_pair, items in sorted(by_direction.items())
        ],
    )


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def render_summary(
    summary: FactBatchSummary,
    results: Sequence[FactPairResult],
    *,
    notes: Sequence[str] = (),
    top: int = TOP_PAIRS,
) -> str:
    """Markdown for `summary.md`: totals, per direction, and the pairs to check."""
    issue_counts = ", ".join(f"{count} {kind}" for kind, count in summary.issues.items())
    lines = [
        "# Fact check",
        "",
        *[f"> {note}" for note in notes],
        *([""] if notes else []),
        f"- Pairs checked: {summary.pairs} "
        f"({summary.pairs_with_facts} have numbers, amounts, IDs or dates in the source)",
        f"- Pairs to check: {summary.pairs_with_issues}",
        f"- Issues: {sum(summary.issues.values())} ({issue_counts})",
        "",
        "## By direction",
        "",
        "| Direction | Pairs | Pairs to check |",
        "| --- | ---: | ---: |",
        *[f"| {d.lang_pair} | {d.pairs} | {d.pairs_with_issues} |" for d in summary.directions],
        "",
        "## Pairs to check",
        "",
    ]
    flagged = [result for result in results if not result.report.ok]
    if not flagged:
        lines.append("None.")
    else:
        lines += ["| Pair | Direction | Issues |", "| --- | --- | --- |"]
        for result in flagged[:top]:
            messages = "<br>".join(_cell(reason) for reason in result.report.reasons())
            lines.append(f"| {_cell(result.id or '-')} | {result.lang_pair} | {messages} |")
        if len(flagged) > top:
            lines += ["", f"… and {len(flagged) - top} more in `results.jsonl`."]
    return "\n".join(lines) + "\n"
