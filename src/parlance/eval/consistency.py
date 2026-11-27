"""Term consistency: is a term rendered the same way across a document? (PAR-176)

For each document and direction, the terms checked are the glossary terms and the
defined terms (PAR-172) that occur in the source of **two or more** items. A term's
candidate renderings are its approved or pinned target, its forbidden variants and every
rendering this run proposed for it. In each item's output, the rendering is the first
candidate found (longest first, as the term check matches); an output with none has an
unrecognised rendering. A term is **rendered one way** when every occurrence has the same
recognised rendering.

The share of terms rendered one way is reported per variant and direction. Each public
test set is one document per direction, so on v0.2 this covers `life-act` only.
Matching uses the profiles' `term_pattern`, so it is as good as the term check.
"""

from collections.abc import Mapping, Sequence

from pydantic import BaseModel

from parlance.eval.document_state import DocumentKey
from parlance.eval.runner import ItemResult
from parlance.glossary.consistency import (
    UNRECOGNISED,
    TermRenderings,
    candidates,
    term_renderings,
)
from parlance.models import DefinedTerm, GlossaryTerm
from parlance.profiles import LanguageProfile, get_profile

__all__ = ["UNRECOGNISED", "ConsistencyRow", "TermRenderings", "consistency_rows"]


class ConsistencyRow(BaseModel):
    """Term consistency for one variant, document and direction."""

    variant: str
    doc_id: str
    pair: str
    terms: int
    one_way: int
    distinct_mean: float | None  # mean number of distinct renderings per term
    terms_detail: list[TermRenderings]

    @property
    def share(self) -> float | None:
        return None if self.terms == 0 else self.one_way / self.terms


def _languages(pair: str) -> tuple[LanguageProfile, LanguageProfile]:
    source, _, target = pair.partition("->")
    return get_profile(source), get_profile(target)


def consistency_rows(
    results: Sequence[ItemResult],
    glossary: Sequence[GlossaryTerm],
    defined: Mapping[DocumentKey, Sequence[DefinedTerm]],
) -> list[ConsistencyRow]:
    """One row per (variant, document, direction) with at least one repeated term."""
    groups: dict[tuple[str, str, str], list[ItemResult]] = {}
    for result in results:
        groups.setdefault((result.mode, result.doc_id, result.pair), []).append(result)
    rows: list[ConsistencyRow] = []
    for (variant, doc_id, pair), group in groups.items():
        source, target = _languages(pair)
        direction = [t for t in glossary if f"{t.source_lang}->{t.target_lang}" == pair]
        options = candidates(direction, defined.get((doc_id, pair), ()))
        detail = term_renderings([(r.source, r.hypothesis) for r in group], options, source, target)
        if not detail:
            continue
        rows.append(
            ConsistencyRow(
                variant=variant,
                doc_id=doc_id,
                pair=pair,
                terms=len(detail),
                one_way=sum(t.one_way for t in detail),
                distinct_mean=sum(len(set(t.renderings)) for t in detail) / len(detail),
                terms_detail=detail,
            )
        )
    return sorted(rows, key=lambda r: (r.pair, r.doc_id, r.variant))


def render_consistency(rows: Sequence[dict[str, object]]) -> list[str]:
    """The summary's term-consistency section, from the manifest's stored rows."""
    if not rows:
        return []
    lines = [
        "",
        "## Term consistency (same term, same rendering across the document)",
        "",
        "| Variant | Pair | Document | Terms in 2+ items | Rendered one way | Share |"
        " Distinct renderings (mean) |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        terms, one_way = int(str(row["terms"])), int(str(row["one_way"]))
        share = f"{one_way / terms:.0%}" if terms else "–"
        distinct = row.get("distinct_mean")
        lines.append(
            f"| `{row['variant']}` | {row['pair']} | {row['doc_id']} | {terms} | {one_way} | "
            f"{share} | {'–' if distinct is None else f'{float(str(distinct)):.2f}'} |"
        )
    lines += [
        "",
        "Terms = glossary and defined terms found in the source of at least two items of "
        "the document. A term is rendered one way when every occurrence uses the same "
        "rendering among its approved or pinned target, its forbidden variants and the "
        "renderings this run proposed; an output with none of them counts against it. Each "
        "public test set is one document per direction, so this covers one document.",
    ]
    return lines
