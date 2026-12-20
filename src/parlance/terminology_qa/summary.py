"""Batch summary: term accuracy, forbidden variants found and the terms missed most often.

Term accuracy is micro-averaged (all hits / all terms found), the same as
`translation_metrics.term_accuracy`, so QA and eval numbers compare directly.
"""

from collections import Counter
from collections.abc import Sequence

from pydantic import BaseModel, Field

from parlance.terminology_qa.check import PairReport, TermFinding
from parlance.translation_metrics import forbidden_count, term_accuracy

TOP_TERMS = 10


class TermCount(BaseModel):
    """A glossary term and how often it was missed (or a banned variant of it was used)."""

    term_id: str
    source_term: str
    target_term: str
    count: int
    forbidden_variant: str | None = None  # set in `forbidden_variants`


class DirectionSummary(BaseModel):
    lang_pair: str
    pairs: int
    terms_found: int
    hits: int
    term_accuracy: float | None
    forbidden: int


class BatchSummary(BaseModel):
    """What a batch of pairs adds up to."""

    pairs: int
    pairs_with_terms: int  # pairs whose source contains at least one glossary term
    terms_found: int  # pair x term occurrences checked
    hits: int
    misses: int
    term_accuracy: float | None  # micro-averaged; None when no term was found
    forbidden: int  # pair x term occurrences where a banned variant was used
    pairs_with_forbidden: int
    directions: list[DirectionSummary] = Field(default_factory=list)
    most_missed: list[TermCount] = Field(default_factory=list)
    forbidden_variants: list[TermCount] = Field(default_factory=list)


def _direction(lang_pair: str, reports: Sequence[PairReport]) -> DirectionSummary:
    term_reports = [r.report for r in reports]
    return DirectionSummary(
        lang_pair=lang_pair,
        pairs=len(reports),
        terms_found=sum(len(r.terms) for r in reports),
        hits=sum(len(r.hit) for r in term_reports),
        term_accuracy=term_accuracy(term_reports),
        forbidden=forbidden_count(term_reports),
    )


def summarize(reports: Sequence[PairReport], top: int = TOP_TERMS) -> BatchSummary:
    """Totals, per-direction figures and the `top` most missed terms and banned variants."""
    term_reports = [r.report for r in reports]
    missed: Counter[str] = Counter()
    forbidden: Counter[tuple[str, str]] = Counter()
    findings: dict[str, TermFinding] = {}
    for report in reports:
        for finding in report.terms:
            findings.setdefault(finding.term_id, finding)
            if finding.status == "missed":
                missed[finding.term_id] += 1
            if finding.forbidden_variant is not None:
                forbidden[(finding.term_id, finding.forbidden_variant)] += 1

    by_direction: dict[str, list[PairReport]] = {}
    for report in reports:
        by_direction.setdefault(report.lang_pair, []).append(report)

    def count(term_id: str, number: int, variant: str | None = None) -> TermCount:
        finding = findings[term_id]
        return TermCount(
            term_id=term_id,
            source_term=finding.source_term,
            target_term=finding.target_term,
            count=number,
            forbidden_variant=variant,
        )

    # Ties broken by term id so the summary is the same on every run.
    most_missed = sorted(missed.items(), key=lambda item: (-item[1], item[0]))[:top]
    variants = sorted(forbidden.items(), key=lambda item: (-item[1], item[0]))[:top]
    hits = sum(len(r.hit) for r in term_reports)
    terms_found = sum(len(r.terms) for r in reports)
    return BatchSummary(
        pairs=len(reports),
        pairs_with_terms=sum(1 for r in reports if r.terms),
        terms_found=terms_found,
        hits=hits,
        misses=terms_found - hits,
        term_accuracy=term_accuracy(term_reports),
        forbidden=forbidden_count(term_reports),
        pairs_with_forbidden=sum(1 for r in term_reports if r.forbidden_used),
        directions=[_direction(pair, items) for pair, items in sorted(by_direction.items())],
        most_missed=[count(term_id, number) for term_id, number in most_missed],
        forbidden_variants=[
            count(term_id, number, variant) for (term_id, variant), number in variants
        ],
    )


def _percent(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1%}"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def render_summary(summary: BatchSummary, *, title: str, notes: Sequence[str] = ()) -> str:
    """Markdown for `summary.md`."""
    lines = [
        f"# {title}",
        "",
        *[f"> {note}" for note in notes],
        *([""] if notes else []),
        f"- Pairs checked: {summary.pairs} ({summary.pairs_with_terms} contain glossary terms)",
        f"- Glossary terms found in sources: {summary.terms_found}",
        f"- Term accuracy: {_percent(summary.term_accuracy)} "
        f"({summary.hits} hit, {summary.misses} missed; micro-averaged)",
        f"- Forbidden variants found: {summary.forbidden} "
        f"(in {summary.pairs_with_forbidden} pairs)",
        "",
        "## By direction",
        "",
        "| Direction | Pairs | Terms found | Term accuracy | Forbidden |",
        "| --- | ---: | ---: | ---: | ---: |",
        *[
            f"| {d.lang_pair} | {d.pairs} | {d.terms_found} | {_percent(d.term_accuracy)} "
            f"| {d.forbidden} |"
            for d in summary.directions
        ],
        "",
        "## Terms missed most often",
        "",
    ]
    if summary.most_missed:
        lines += [
            "| Term | Source term | Approved target | Missed |",
            "| --- | --- | --- | ---: |",
            *[
                f"| {t.term_id} | {_cell(t.source_term)} | {_cell(t.target_term)} | {t.count} |"
                for t in summary.most_missed
            ],
        ]
    else:
        lines.append("None.")
    lines += ["", "## Forbidden variants found", ""]
    if summary.forbidden_variants:
        lines += [
            "| Term | Source term | Approved target | Variant used | Pairs |",
            "| --- | --- | --- | --- | ---: |",
            *[
                f"| {t.term_id} | {_cell(t.source_term)} | {_cell(t.target_term)} "
                f"| {_cell(t.forbidden_variant or '')} | {t.count} |"
                for t in summary.forbidden_variants
            ],
        ]
    else:
        lines.append("None.")
    return "\n".join(lines) + "\n"
