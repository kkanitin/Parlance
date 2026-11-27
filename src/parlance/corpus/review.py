"""Native-speaker review round trip: export a sheet, import decisions, measure agreement.

A reviewer fills one row per item: ``decision`` is ``accept``, ``fix`` (with a
corrected reference and/or corrected expected terms) or ``reject``. Importing
sets ``review_status`` (approved / fixed), applies fixes and removes rejected
items. Two reviewers' sheets for the same items give an agreement figure
(percent agreement and Cohen's kappa over the three decisions).
"""

import csv
import random
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from parlance.eval.dataset import EvalItem
from parlance.models import GlossaryTerm

Decision = Literal["accept", "fix", "reject"]
DECISIONS: tuple[Decision, ...] = ("accept", "fix", "reject")

SHEET_COLUMNS = (
    "id",
    "direction",
    "doc_id",
    "context_before",  # e.g. the provision a list item belongs to; judge the item with it
    "source",
    "reference",
    "expected_terms",
    "expected_terms_text",
    "decision",
    "corrected_reference",
    "corrected_expected_terms",
    "reviewer",
    "comment",
)


class ReviewSheetError(ValueError):
    """Malformed review sheet; message names the row."""


@dataclass(frozen=True)
class ReviewRow:
    item_id: str
    decision: Decision | None
    corrected_reference: str
    corrected_expected_terms: list[str] | None  # None = keep the existing labels
    reviewer: str
    comment: str


def sample_items(items: list[EvalItem], size: int, seed: int) -> list[EvalItem]:
    """A seeded sample for a second reviewer, stratified by direction and document.

    Every (direction, document) stratum gets one item; the rest are allocated in
    proportion to what each stratum has left (largest remainder, ties in stratum
    order). The sample keeps test-set order, so the same seed gives the same sheet.
    """
    strata: dict[tuple[str, str], list[EvalItem]] = {}
    for item in items:
        strata.setdefault((item.pair_label, item.doc_id), []).append(item)
    if not len(strata) <= size <= len(items):
        raise ValueError(
            f"sample size must be between {len(strata)} (one per direction and document) "
            f"and {len(items)}, got {size}"
        )
    left = {key: len(members) - 1 for key, members in strata.items()}
    extra = size - len(strata)
    total_left = sum(left.values())
    quotas = {key: extra * n / total_left if total_left else 0.0 for key, n in left.items()}
    counts = {key: 1 + int(q) for key, q in quotas.items()}
    by_remainder = sorted(strata, key=lambda key: -(quotas[key] - int(quotas[key])))
    for key in by_remainder[: size - sum(counts.values())]:
        counts[key] += 1
    rng = random.Random(seed)  # noqa: S311 - seeded, reproducible sampling; not security
    chosen = {
        item.id for key, members in strata.items() for item in rng.sample(members, counts[key])
    }
    return [item for item in items if item.id in chosen]


def export_sheet(items: list[EvalItem], glossary: list[GlossaryTerm], path: Path) -> None:
    """Write one row per item; decision columns are left empty for the reviewer."""
    by_id = {t.term_id: t for t in glossary}
    with path.open("w", encoding="utf-8-sig", newline="") as handle:  # BOM: Excel opens Thai
        writer = csv.DictWriter(handle, fieldnames=list(SHEET_COLUMNS), lineterminator="\n")
        writer.writeheader()
        for item in items:
            terms_text = "; ".join(
                f"{by_id[tid].source_term} → {by_id[tid].target_term}"
                for tid in item.expected_terms
                if tid in by_id
            )
            writer.writerow(
                {
                    "id": item.id,
                    "direction": item.pair_label,
                    "doc_id": item.doc_id,
                    "context_before": item.context_before,
                    "source": item.source,
                    "reference": item.reference,
                    "expected_terms": "|".join(item.expected_terms),
                    "expected_terms_text": terms_text,
                }
            )


def write_relabel_sheet(
    items: list[EvalItem],
    labels: dict[str, list[str]],
    glossary: list[GlossaryTerm],
    path: Path,
    *,
    reviewer: str,
    rule: str,
) -> int:
    """Write a review sheet that relabels expected terms (PAR-200); returns its row count.

    One ``fix`` row per item whose labels in ``labels`` differ from its current ones,
    with ``corrected_expected_terms`` set (``-`` for none) and a comment naming the
    rule and the terms added and removed, so the change goes in through
    ``review-import`` and stays reviewable. Items whose labels do not change get no row.
    ``expected_terms_text`` shows the new labels, for the person checking the sheet.
    """
    by_id = {t.term_id: t for t in glossary}
    written = 0
    with path.open("w", encoding="utf-8-sig", newline="") as handle:  # BOM: Excel opens Thai
        writer = csv.DictWriter(handle, fieldnames=list(SHEET_COLUMNS), lineterminator="\n")
        writer.writeheader()
        for item in items:
            new = labels[item.id]
            if new == item.expected_terms:
                continue
            added = [t for t in new if t not in item.expected_terms]
            removed = [t for t in item.expected_terms if t not in new]
            changes = [
                f"added {'|'.join(added)}" if added else "",
                f"removed {'|'.join(removed)}" if removed else "",
            ]
            writer.writerow(
                {
                    "id": item.id,
                    "direction": item.pair_label,
                    "doc_id": item.doc_id,
                    "context_before": item.context_before,
                    "source": item.source,
                    "reference": item.reference,
                    "expected_terms": "|".join(item.expected_terms),
                    "expected_terms_text": "; ".join(
                        f"{by_id[tid].source_term} → {by_id[tid].target_term}"
                        for tid in new
                        if tid in by_id
                    ),
                    "decision": "fix",
                    "corrected_expected_terms": "|".join(new) or "-",
                    "reviewer": reviewer,
                    "comment": f"rule {rule}: " + "; ".join(c for c in changes if c),
                }
            )
            written += 1
    return written


def read_sheet(path: Path) -> list[ReviewRow]:
    rows: list[ReviewRow] = []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        missing = {"id", "decision"} - set(reader.fieldnames or [])
        if missing:
            raise ReviewSheetError(f"{path}: missing columns {sorted(missing)}")
        for line_no, raw in enumerate(reader, start=2):
            decision = (raw.get("decision") or "").strip().lower() or None
            if decision is not None and decision not in DECISIONS:
                raise ReviewSheetError(
                    f"{path}:{line_no}: decision must be one of {DECISIONS}, got {decision!r}"
                )
            corrected_terms = (raw.get("corrected_expected_terms") or "").strip()
            corrected_reference = " ".join((raw.get("corrected_reference") or "").split())
            if decision == "fix" and not (corrected_reference or corrected_terms):
                raise ReviewSheetError(
                    f"{path}:{line_no}: 'fix' needs a corrected reference or corrected terms"
                )
            rows.append(
                ReviewRow(
                    item_id=(raw.get("id") or "").strip(),
                    decision=cast(Decision | None, decision),
                    corrected_reference=corrected_reference,
                    corrected_expected_terms=(
                        None
                        if not corrected_terms
                        else []
                        if corrected_terms == "-"
                        else [t.strip() for t in corrected_terms.split("|") if t.strip()]
                    ),
                    reviewer=(raw.get("reviewer") or "").strip(),
                    comment=(raw.get("comment") or "").strip(),
                )
            )
    return rows


@dataclass
class ImportResult:
    items: list[EvalItem]
    rejected: list[str]
    unknown_ids: list[str]
    counts: Counter[str]


def apply_review(items: list[EvalItem], rows: list[ReviewRow]) -> ImportResult:
    """Apply decisions. Rows without a decision leave the item as it is."""
    by_id = {row.item_id: row for row in rows}
    known = {item.id for item in items}
    kept: list[EvalItem] = []
    rejected: list[str] = []
    counts: Counter[str] = Counter()
    for item in items:
        row = by_id.get(item.id)
        if row is None or row.decision is None:
            kept.append(item)
            counts["unreviewed"] += 1
            continue
        counts[row.decision] += 1
        if row.decision == "reject":
            rejected.append(item.id)
            continue
        if row.decision == "accept":
            kept.append(item.model_copy(update={"review_status": "approved"}))
            continue
        update: dict[str, object] = {"review_status": "fixed"}
        if row.corrected_reference:
            update["reference"] = row.corrected_reference
        if row.corrected_expected_terms is not None:
            update["expected_terms"] = row.corrected_expected_terms
        kept.append(item.model_copy(update=update))
    unknown = sorted(set(by_id) - known)
    return ImportResult(kept, rejected, unknown, counts)


@dataclass(frozen=True)
class Agreement:
    items: int  # decided by both reviewers
    percent: float
    kappa: float | None  # None when chance agreement is 1 (both always chose the same)
    confusion: dict[tuple[str, str], int]


def agreement(first: list[ReviewRow], second: list[ReviewRow]) -> Agreement:
    """Agreement between two reviewers on the items both decided."""
    a = {r.item_id: r.decision for r in first if r.decision}
    b = {r.item_id: r.decision for r in second if r.decision}
    shared = sorted(set(a) & set(b))
    if not shared:
        raise ValueError("the two sheets have no item decided by both reviewers")
    pairs = [(str(a[i]), str(b[i])) for i in shared]
    n = len(pairs)
    observed = sum(1 for x, y in pairs if x == y) / n
    first_marginal = Counter(x for x, _ in pairs)
    second_marginal = Counter(y for _, y in pairs)
    expected = sum(first_marginal[d] * second_marginal[d] for d in DECISIONS) / (n * n)
    kappa = None if expected == 1 else (observed - expected) / (1 - expected)
    return Agreement(n, observed, kappa, dict(Counter(pairs)))
