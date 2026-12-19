"""Calibrate the L4 MQM judge against a bilingual reviewer (PAR-205).

The round trip:

1. ``sample_segments`` draws a seeded sample of a scored run's outputs: ``focus`` items
   of one variant per direction (the one whose "no edits needed" rate is measured), plus
   ``others`` items per direction from the other variants, to widen the range of
   quality the judge is compared on. No item appears twice.
2. ``write_sheet`` writes a blind grading sheet: segment number, direction, the target
   locale the judge was told, context, source and translation. It never shows the
   variant, the reference or the judge's score. The sheet holds text, so it goes in a
   git-ignored folder. A text cell that Excel would read as a formula gets a leading
   apostrophe.
3. The reviewer fills ``errors`` with MQM errors in the judge's own categories and
   severities (``critique.v2``) and ``accept`` with yes or no: would they ship the
   translation with no edits.
4. ``read_grades`` reads the sheet back, checking each row's direction and document
   against its segment, so a sheet of an earlier draw is refused. The committed
   annotations hold ids, variants, categories, severities and the accept decision, never
   text.
5. ``calibration_report`` compares reviewer and judge per segment, with no span
   alignment: Spearman correlation of MQM, precision and recall of "has a major or
   critical error", and Cohen's kappa (unweighted and quadratic-weighted) on the worst
   severity. It also gives the "no edits needed" rate with a Wilson interval.

The judge side is the run's stored scorecard: the mean over its judge repeats.
``judge_worst_severity`` turns the mean counts per severity into one level (rule in its
docstring), fixed before any reviewer grade was read.
"""

import csv
import math
import random
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, get_args

import numpy as np
import numpy.typing as npt
from pydantic import BaseModel, Field

from parlance.eval.dataset import EvalItem
from parlance.eval.runner import ItemResult
from parlance.eval.scorecard import ItemScores
from parlance.models import MqmCategory, MqmSeverity, MqmSubtype
from parlance.profiles import get_profile
from parlance.scoring.mqm import mqm_score, target_words

DEFAULT_SEED = 20261206
DEFAULT_FOCUS_VARIANT = "full"
DEFAULT_FOCUS_PER_DIRECTION = 10
DEFAULT_OTHERS_PER_DIRECTION = 5
DEFAULT_BOOTSTRAP_RESAMPLES = 2000
CONFIDENCE = 0.95
# A judge severity counts when its mean count over the repeats reaches this: in most
# repeats when there are three, in the one run when there is one.
JUDGE_PRESENCE = 0.5

Severity = Literal["none", "minor", "major", "critical"]
SEVERITIES: tuple[Severity, ...] = ("none", "minor", "major", "critical")
CATEGORIES: tuple[str, ...] = get_args(MqmCategory)
ERROR_SEVERITIES: tuple[str, ...] = get_args(MqmSeverity)
SUBTYPES: tuple[str, ...] = get_args(MqmSubtype)
TRANSLATIONESE_CATEGORIES = frozenset({"fluency", "style"})  # critique.v2's rule
NO_ERRORS = "none"

SHEET_COLUMNS = (
    "segment",
    "direction",
    "target_locale",  # the locale the judge was told the translation is for
    "doc_id",
    "context_before",  # the provision a list item belongs to: grade the item with it
    "source",
    "translation",
    "errors",  # "accuracy/major; fluency/minor/translationese", or "none"
    "accept",  # yes: you would ship it with no edits; no: it needs an edit
    "comment",  # for the reviewer; not committed
)
# A cell starting with one of these is a formula to Excel (CSV injection); written with a
# leading apostrophe instead, which Excel shows as text.
FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


class CalibrationError(ValueError):
    """A sample or a graded sheet that cannot be used; the message names the row."""


class SampledSegment(BaseModel):
    """One sampled output and what the judge said about it: ids and numbers, no text."""

    segment: str  # the number on the sheet, e.g. "s07"
    item_id: str
    variant: str
    pair: str
    # None in a sample drawn before they were recorded (PAR-205's own sample).
    doc_id: str | None = None
    target_locale: str | None = None  # the locale the judge was told
    target_words: int  # as the MQM layer counts them, so reviewer MQM matches the judge's
    judge_mqm: float
    judge_errors: dict[str, float]  # mean count per severity over the judge repeats
    judge_repeats: int


class CalibrationSample(BaseModel):
    """The committed key of a calibration sheet: which output each segment is."""

    run: str
    dataset: str
    dataset_version: str | None
    dataset_sha256: str
    critic_model: str | None
    critique_template: str | None
    mqm_severity_weights: dict[str, float]
    seed: int
    focus_variant: str
    focus_per_direction: int
    others_per_direction: int
    segments: list[SampledSegment]


class ReviewerError(BaseModel):
    category: MqmCategory
    severity: MqmSeverity
    subtype: MqmSubtype | None = None


class SegmentGrade(BaseModel):
    """The reviewer's grade of one segment, as committed: no text."""

    segment: str
    item_id: str
    variant: str
    pair: str
    errors: list[ReviewerError] = Field(default_factory=list)
    accept: bool
    reviewer: str
    reviewed_on: str  # ISO date


# --- Sampling ---------------------------------------------------------------------------


def _eligible(
    scores: Sequence[ItemScores], results: Mapping[tuple[str, str], ItemResult]
) -> list[ItemScores]:
    """Rows the judge scored and that have a translation to show."""
    rows = []
    for row in scores:
        result = results.get((row.item_id, row.variant))
        if row.scored and row.mqm is not None and result is not None and result.hypothesis:
            rows.append(row)
    return sorted(rows, key=lambda row: (row.pair, row.variant, row.item_id))


def _allocate(total: int, variants: Sequence[str], rng: random.Random) -> dict[str, int]:
    """``total`` split as evenly as possible over ``variants``; the extra ones by lot."""
    counts = {variant: total // len(variants) for variant in variants}
    for variant in rng.sample(list(variants), total % len(variants)):
        counts[variant] += 1
    return counts


def sample_segments(
    scores: Sequence[ItemScores],
    results: Sequence[ItemResult],
    *,
    seed: int = DEFAULT_SEED,
    focus_variant: str = DEFAULT_FOCUS_VARIANT,
    focus_per_direction: int = DEFAULT_FOCUS_PER_DIRECTION,
    others_per_direction: int = DEFAULT_OTHERS_PER_DIRECTION,
) -> list[tuple[ItemScores, ItemResult]]:
    """A seeded sample of scored outputs, grouped by direction and shuffled within it.

    Per direction (in sorted order): ``focus_per_direction`` items of ``focus_variant``,
    then ``others_per_direction`` items split evenly over the other variants (the
    remainder by lot), never an item already drawn. The same inputs and seed give the
    same sample. Every direction of the run must have outputs the judge scored: one it
    never scored (``eval-score --no-critic``) is an error, not left out.
    """
    by_key = {(result.item_id, result.mode): result for result in results}
    eligible = _eligible(scores, by_key)
    directions = sorted({row.pair for row in scores})
    if not directions:
        raise CalibrationError("the run has no scored output to sample")
    rng = random.Random(seed)  # noqa: S311 - seeded, reproducible sampling; not security
    sample: list[tuple[ItemScores, ItemResult]] = []
    for pair in directions:
        rows = [row for row in eligible if row.pair == pair]
        if not rows:
            raise CalibrationError(
                f"{pair}: the judge scored no output with a translation "
                "(was the run scored with --no-critic?)"
            )
        focus = [row for row in rows if row.variant == focus_variant]
        if len(focus) < focus_per_direction:
            raise CalibrationError(
                f"{pair}: {len(focus)} scored {focus_variant!r} outputs, "
                f"{focus_per_direction} wanted"
            )
        chosen = rng.sample(focus, focus_per_direction)
        drawn = {row.item_id for row in chosen}
        others = sorted({row.variant for row in rows} - {focus_variant})
        if others_per_direction and not others:
            raise CalibrationError(f"{pair}: no variant other than {focus_variant!r}")
        for variant, count in (
            _allocate(others_per_direction, others, rng) if others else {}
        ).items():
            pool = [r for r in rows if r.variant == variant and r.item_id not in drawn]
            if len(pool) < count:
                raise CalibrationError(f"{pair}: {len(pool)} {variant!r} outputs, {count} wanted")
            picked = rng.sample(pool, count)
            chosen.extend(picked)
            drawn.update(row.item_id for row in picked)
        rng.shuffle(chosen)
        sample.extend((row, by_key[(row.item_id, row.variant)]) for row in chosen)
    if not sample:
        raise CalibrationError("the sample is empty")
    return sample


def target_locale(item: EvalItem) -> str:
    """The locale the judge was told the translation is for, as ``eval-score`` gives it."""
    return item.target_locale or get_profile(item.target_lang).default_locale


def build_sample(
    drawn: Sequence[tuple[ItemScores, ItemResult]],
    *,
    items: Mapping[str, EvalItem] | None = None,
    run: str,
    dataset: str,
    dataset_version: str | None,
    dataset_sha256: str,
    critic_model: str | None,
    critique_template: str | None,
    mqm_severity_weights: Mapping[str, float],
    seed: int,
    focus_variant: str,
    focus_per_direction: int,
    others_per_direction: int,
) -> CalibrationSample:
    """The committed key of ``drawn``: segment numbers s01, s02, … in sheet order.

    ``items`` (the run's test items, with its target-locale overrides) give each segment
    its target locale.
    """
    width = max(2, len(str(len(drawn))))
    segments = []
    for number, (row, result) in enumerate(drawn, start=1):
        target = get_profile(row.pair.split("->")[1])
        segments.append(
            SampledSegment(
                segment=f"s{number:0{width}d}",
                item_id=row.item_id,
                variant=row.variant,
                pair=row.pair,
                doc_id=row.doc_id,
                target_locale=target_locale(items[row.item_id]) if items is not None else None,
                target_words=target_words(result.hypothesis or "", target),
                judge_mqm=float(row.mqm or 0.0),
                judge_errors={s: float(row.mqm_errors.get(s, 0.0)) for s in ERROR_SEVERITIES},
                judge_repeats=row.repeats,
            )
        )
    return CalibrationSample(
        run=run,
        dataset=dataset,
        dataset_version=dataset_version,
        dataset_sha256=dataset_sha256,
        critic_model=critic_model,
        critique_template=critique_template,
        mqm_severity_weights=dict(mqm_severity_weights),
        seed=seed,
        focus_variant=focus_variant,
        focus_per_direction=focus_per_direction,
        others_per_direction=others_per_direction,
        segments=segments,
    )


def write_sheet(
    sample: CalibrationSample,
    results: Sequence[ItemResult],
    items: Mapping[str, EvalItem],
    path: Path,
) -> None:
    """The blind grading sheet: no variant, no reference, no judge score.

    ``items`` carry the run's target-locale overrides, so the locale column shows what
    the judge was told. Text that Excel would run as a formula gets a leading apostrophe.
    """
    by_key = {(result.item_id, result.mode): result for result in results}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:  # BOM: Excel opens Thai
        writer = csv.DictWriter(handle, fieldnames=list(SHEET_COLUMNS), lineterminator="\n")
        writer.writeheader()
        for segment in sample.segments:
            item = items[segment.item_id]
            text = {
                "direction": segment.pair.replace("->", "→"),
                "target_locale": segment.target_locale or target_locale(item),
                "doc_id": item.doc_id,
                "context_before": item.context_before,
                "source": item.source,
                "translation": by_key[(segment.item_id, segment.variant)].hypothesis or "",
            }
            writer.writerow(
                {"segment": segment.segment}
                | {column: _as_text(value) for column, value in text.items()}
            )


def _as_text(value: str) -> str:
    """``value`` as a cell Excel shows as text: an apostrophe before a formula start."""
    return f"'{value}" if value.startswith(FORMULA_STARTS) else value


def _from_text(cell: str) -> str:
    """A cell ``_as_text`` wrote, back as the value: its apostrophe taken off, stripped."""
    if cell.startswith("'") and cell[1:].startswith(FORMULA_STARTS):
        cell = cell[1:]
    return cell.strip()


# --- Reading the reviewer's sheet -------------------------------------------------------


def parse_errors(cell: str) -> list[ReviewerError]:
    """``"accuracy/major; fluency/minor/translationese"`` → errors; ``"none"`` → []."""
    text = cell.strip().lower()
    if text == NO_ERRORS:
        return []
    errors = []
    for entry in (part.strip() for part in text.split(";")):
        if not entry:
            continue
        fields = [field.strip() for field in entry.split("/")]
        if len(fields) not in (2, 3):
            raise CalibrationError(f"{entry!r} is not category/severity[/translationese]")
        category, severity = fields[0], fields[1]
        subtype = fields[2] if len(fields) == 3 else None
        if category not in CATEGORIES:
            raise CalibrationError(f"{entry!r}: category must be one of {CATEGORIES}")
        if severity not in ERROR_SEVERITIES:
            raise CalibrationError(f"{entry!r}: severity must be one of {ERROR_SEVERITIES}")
        if subtype is not None:
            if subtype not in SUBTYPES:
                raise CalibrationError(f"{entry!r}: the only subtype is {SUBTYPES}")
            if category not in TRANSLATIONESE_CATEGORIES:
                raise CalibrationError(f"{entry!r}: translationese is a fluency or style error")
        errors.append(
            ReviewerError.model_validate(
                {"category": category, "severity": severity, "subtype": subtype}
            )
        )
    if not errors:
        raise CalibrationError(f"write {NO_ERRORS!r} for a segment with no error, not {cell!r}")
    return errors


def _accept(cell: str) -> bool:
    text = cell.strip().lower()
    if text in ("yes", "y"):
        return True
    if text in ("no", "n"):
        return False
    raise CalibrationError(f"accept must be yes or no, got {cell!r}")


def _check_row(raw: Mapping[str, str | None], segment: SampledSegment, where: str) -> None:
    """The row is the output the sample says: same direction and document.

    A column the sheet lacks, and a document the sample did not record, are not checked.
    """
    if "direction" in raw:
        direction = _from_text(raw["direction"] or "").replace("→", "->")
        if direction != segment.pair:
            raise CalibrationError(
                f"{where}: direction {raw['direction']!r}, but the sample's "
                f"{segment.segment} is {segment.pair.replace('->', '→')}; is the sheet "
                "from another draw?"
            )
    if "doc_id" in raw and segment.doc_id is not None:
        doc_id = _from_text(raw["doc_id"] or "")
        if doc_id != segment.doc_id:
            raise CalibrationError(
                f"{where}: doc_id {raw['doc_id']!r}, but the sample's {segment.segment} is "
                f"in {segment.doc_id}; is the sheet from another draw?"
            )


def read_grades(
    path: Path,
    sample: CalibrationSample,
    *,
    reviewer: str,
    reviewed_on: str,
    reviewer_by_pair: Mapping[str, str] | None = None,
) -> list[SegmentGrade]:
    """The graded sheet as committed grades, in sample order.

    Every segment of ``sample`` must be graded once (``errors`` and ``accept`` both
    filled) and no other segment may appear; otherwise nothing is returned. A row whose
    direction or doc_id differs from its segment's is refused: the sheet is from another
    draw.
    ``reviewer_by_pair`` names who graded a direction ("th->en") when it was not
    ``reviewer``, so a delegated half of the sheet is recorded as such.
    """
    by_segment = {segment.segment: segment for segment in sample.segments}
    reviewer_by_pair = dict(reviewer_by_pair or {})
    unknown = sorted(set(reviewer_by_pair) - {segment.pair for segment in sample.segments})
    if unknown:
        raise CalibrationError(f"no segment of the sample is in {', '.join(unknown)}")
    grades: dict[str, SegmentGrade] = {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        missing = {"segment", "errors", "accept"} - set(reader.fieldnames or [])
        if missing:
            raise CalibrationError(f"{path}: missing columns {sorted(missing)}")
        for line, raw in enumerate(reader, start=2):
            name = (raw.get("segment") or "").strip()
            where = f"{path}:{line} ({name or 'no segment'})"
            if name not in by_segment:
                raise CalibrationError(f"{where}: not a segment of the sample")
            if name in grades:
                raise CalibrationError(f"{where}: graded twice")
            segment = by_segment[name]
            _check_row(raw, segment, where)
            errors_cell, accept_cell = raw.get("errors") or "", raw.get("accept") or ""
            if not errors_cell.strip() or not accept_cell.strip():
                raise CalibrationError(f"{where}: fill both 'errors' and 'accept'")
            try:
                errors, accept = parse_errors(errors_cell), _accept(accept_cell)
            except CalibrationError as exc:
                raise CalibrationError(f"{where}: {exc}") from exc
            grades[name] = SegmentGrade(
                segment=name,
                item_id=segment.item_id,
                variant=segment.variant,
                pair=segment.pair,
                errors=errors,
                accept=accept,
                reviewer=reviewer_by_pair.get(segment.pair, reviewer),
                reviewed_on=reviewed_on,
            )
    ungraded = [name for name in by_segment if name not in grades]
    if ungraded:
        raise CalibrationError(f"{path}: not graded: {', '.join(ungraded)}")
    return [grades[segment.segment] for segment in sample.segments]


def accepted_with_serious_errors(grades: Sequence[SegmentGrade]) -> list[str]:
    """Segments accepted with no edits that also carry a major or critical error."""
    return [
        g.segment
        for g in grades
        if g.accept and reviewer_worst_severity(g) in ("major", "critical")
    ]


def rejected_without_errors(grades: Sequence[SegmentGrade]) -> list[str]:
    """Segments that need an edit by ``accept`` but have no error by ``errors``."""
    return [grade.segment for grade in grades if not grade.accept and not grade.errors]


def write_grades(grades: Sequence[SegmentGrade], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(grade.model_dump_json(exclude_none=True) + "\n" for grade in grades),
        encoding="utf-8",
    )


def load_grades(path: Path) -> list[SegmentGrade]:
    return [
        SegmentGrade.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


# --- Statistics -------------------------------------------------------------------------


def judge_worst_severity(errors: Mapping[str, float]) -> Severity:
    """The worst severity the judge reported, from mean counts over its repeats.

    The highest severity ``s`` whose mean count at ``s`` or above reaches
    ``JUDGE_PRESENCE`` (0.5): one major in 2 of 3 repeats is major, in 1 of 3 it is not.
    """
    at_or_above = 0.0
    for severity in ("critical", "major", "minor"):
        at_or_above += errors.get(severity, 0.0)
        if at_or_above >= JUDGE_PRESENCE:
            return severity
    return "none"


def reviewer_worst_severity(grade: SegmentGrade) -> Severity:
    found = {error.severity for error in grade.errors}
    for severity in ("critical", "major", "minor"):
        if severity in found:
            return severity
    return "none"


def reviewer_mqm(grade: SegmentGrade, words: int, weights: Mapping[str, float]) -> float | None:
    """The reviewer's MQM by the judge's formula; None for a translation with no words."""
    if not words:
        return None
    return mqm_score(sum(weights[error.severity] for error in grade.errors), words)


def _ranks(values: Sequence[float]) -> npt.NDArray[np.float64]:
    """Ranks from 1, ties sharing the mean of their ranks."""
    array = np.asarray(values, dtype=float)
    order = np.argsort(array, kind="mergesort")
    ranks = np.empty(len(array))
    position = 0
    while position < len(array):
        end = position
        while end + 1 < len(array) and array[order[end + 1]] == array[order[position]]:
            end += 1
        ranks[order[position : end + 1]] = (position + end) / 2 + 1
        position = end + 1
    return ranks


def spearman(first: Sequence[float], second: Sequence[float]) -> float | None:
    """Spearman's rho with tied ranks; None when either side is constant."""
    if len(first) != len(second):
        raise ValueError("the two samples differ in length")
    if len(first) < 2:
        return None
    a, b = _ranks(first), _ranks(second)
    a, b = a - a.mean(), b - b.mean()
    spread = math.sqrt(float((a * a).sum() * (b * b).sum()))
    return None if spread == 0 else float((a * b).sum() / spread)


def spearman_interval(
    first: Sequence[float], second: Sequence[float], *, seed: int, resamples: int
) -> tuple[float, float] | None:
    """Percentile bootstrap interval of rho over segments; resamples with a constant
    side are skipped. None when fewer than half the resamples give a value."""
    rng = np.random.default_rng(seed)
    n = len(first)
    a, b = np.asarray(first, dtype=float), np.asarray(second, dtype=float)
    values = []
    for _ in range(resamples):
        index = rng.integers(0, n, n)
        rho = spearman(a[index].tolist(), b[index].tolist())
        if rho is not None:
            values.append(rho)
    if len(values) < resamples / 2:
        return None
    tail = (1 - CONFIDENCE) / 2 * 100
    low, high = np.percentile(values, [tail, 100 - tail])
    return float(low), float(high)


def cohen_kappa(
    pairs: Sequence[tuple[Severity, Severity]], *, weighted: bool = False
) -> float | None:
    """Cohen's kappa over the four severity levels; quadratic weights if ``weighted``.

    None when chance agreement is perfect (both raters always gave one same level).
    """
    k = len(SEVERITIES)
    level = {severity: index for index, severity in enumerate(SEVERITIES)}
    observed = np.zeros((k, k))
    for first, second in pairs:
        observed[level[first], level[second]] += 1
    n = observed.sum()
    if n == 0:
        return None
    observed /= n
    expected = np.outer(observed.sum(axis=1), observed.sum(axis=0))
    i, j = np.indices((k, k))
    disagreement = ((i - j) ** 2 / (k - 1) ** 2) if weighted else (i != j).astype(float)
    chance = float((disagreement * expected).sum())
    if chance == 0:
        return None
    return 1 - float((disagreement * observed).sum()) / chance


def wilson_interval(successes: int, total: int) -> tuple[float, float]:
    """Wilson score interval of a proportion at ``CONFIDENCE``."""
    if total == 0:
        raise ValueError("no trials")
    z = 1.959963984540054  # two-sided 95%
    p = successes / total
    centre = (p + z * z / (2 * total)) / (1 + z * z / total)
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return max(0.0, centre - half), min(1.0, centre + half)


@dataclass(frozen=True)
class Agreement:
    """Judge vs reviewer on one set of segments."""

    segments: int
    spearman: float | None
    spearman_interval: tuple[float, float] | None
    judge_serious: int  # segments the judge gave a major or critical error
    reviewer_serious: int
    both_serious: int
    precision: float | None  # of the judge's major/critical flags, the share the reviewer shares
    recall: float | None  # of the reviewer's major/critical segments, the share the judge flags
    kappa: float | None
    weighted_kappa: float | None
    severity_pairs: dict[str, int]  # "judge/reviewer" → segments


@dataclass(frozen=True)
class NoEditsRate:
    accepted: int
    segments: int
    rate: float
    interval: tuple[float, float]


@dataclass(frozen=True)
class CalibrationReport:
    reviewers: dict[str, str]  # direction → who graded it
    reviewed_on: str
    agreement: dict[str, Agreement]  # "all" and each direction
    no_edits: dict[str, NoEditsRate]  # "<variant> <pair>", "<variant> all", "all <pair>"
    accepted_with_serious_errors: list[str]


SERIOUS = frozenset({"major", "critical"})


def _agreement(
    pairs: Sequence[tuple[SampledSegment, SegmentGrade]],
    weights: Mapping[str, float],
    *,
    seed: int,
    resamples: int,
) -> Agreement:
    judge_scores: list[float] = []
    reviewer_scores: list[float] = []
    severities: list[tuple[Severity, Severity]] = []
    for segment, grade in pairs:
        severities.append(
            (judge_worst_severity(segment.judge_errors), reviewer_worst_severity(grade))
        )
        score = reviewer_mqm(grade, segment.target_words, weights)
        if score is not None:
            judge_scores.append(segment.judge_mqm)
            reviewer_scores.append(score)
    judge_serious = sum(1 for judge, _ in severities if judge in SERIOUS)
    reviewer_serious = sum(1 for _, reviewer in severities if reviewer in SERIOUS)
    both = sum(1 for judge, reviewer in severities if judge in SERIOUS and reviewer in SERIOUS)
    return Agreement(
        segments=len(pairs),
        spearman=spearman(judge_scores, reviewer_scores),
        spearman_interval=spearman_interval(
            judge_scores, reviewer_scores, seed=seed, resamples=resamples
        )
        if len(judge_scores) >= 3
        else None,
        judge_serious=judge_serious,
        reviewer_serious=reviewer_serious,
        both_serious=both,
        precision=both / judge_serious if judge_serious else None,
        recall=both / reviewer_serious if reviewer_serious else None,
        kappa=cohen_kappa(severities),
        weighted_kappa=cohen_kappa(severities, weighted=True),
        severity_pairs=dict(sorted(Counter(f"{j}/{r}" for j, r in severities).items())),
    )


def _rate(grades: Sequence[SegmentGrade]) -> NoEditsRate:
    accepted = sum(1 for grade in grades if grade.accept)
    return NoEditsRate(
        accepted=accepted,
        segments=len(grades),
        rate=accepted / len(grades),
        interval=wilson_interval(accepted, len(grades)),
    )


def check_grades(sample: CalibrationSample, grades: Sequence[SegmentGrade]) -> dict[str, str]:
    """Check that the grades are this sample's, and return the reviewer of each direction.

    Every segment needs exactly one grade, of its own output (item, variant and direction),
    so grades of another draw with the same segment names are refused. Each direction
    needs one reviewer.
    """
    by_segment = {grade.segment: grade for grade in grades}
    if len(grades) != len(sample.segments) or set(by_segment) != {
        segment.segment for segment in sample.segments
    }:
        raise CalibrationError("the grades are not for the segments of this sample")
    for segment in sample.segments:
        grade = by_segment[segment.segment]
        graded = (grade.item_id, grade.variant, grade.pair)
        if graded != (segment.item_id, segment.variant, segment.pair):
            raise CalibrationError(
                f"{segment.segment}: graded as {' '.join(graded)}, but the sample has "
                f"{segment.item_id} {segment.variant} {segment.pair}; the grades are of "
                "another draw"
            )
    reviewers: dict[str, str] = {}
    for pair in sorted({segment.pair for segment in sample.segments}):
        names = sorted({grade.reviewer for grade in grades if grade.pair == pair})
        if len(names) != 1:
            raise CalibrationError(f"one reviewer per direction expected, {pair} has {names}")
        reviewers[pair] = names[0]
    return reviewers


def calibration_report(
    sample: CalibrationSample,
    grades: Sequence[SegmentGrade],
    *,
    resamples: int = DEFAULT_BOOTSTRAP_RESAMPLES,
) -> CalibrationReport:
    """Agreement and the "no edits needed" rate, overall and per direction.

    Each grade must be of its segment's output (item, variant and direction), so grades
    of another draw with the same segment names are refused.
    """
    reviewers = check_grades(sample, grades)
    by_segment = {grade.segment: grade for grade in grades}
    dates = sorted({grade.reviewed_on for grade in grades})
    if len(dates) != 1:
        raise CalibrationError(f"one date expected, got {dates}")
    pairs = [(segment, by_segment[segment.segment]) for segment in sample.segments]
    weights = sample.mqm_severity_weights
    directions = sorted({segment.pair for segment in sample.segments})
    agreement = {
        "all": _agreement(pairs, weights, seed=sample.seed, resamples=resamples),
        **{
            pair: _agreement(
                [p for p in pairs if p[0].pair == pair],
                weights,
                seed=sample.seed,
                resamples=resamples,
            )
            for pair in directions
        },
    }
    focus = [grade for _, grade in pairs if grade.variant == sample.focus_variant]
    no_edits: dict[str, NoEditsRate] = {}
    for pair in directions:
        no_edits[f"{sample.focus_variant} {pair}"] = _rate([g for g in focus if g.pair == pair])
    no_edits[f"{sample.focus_variant} all"] = _rate(focus)
    for pair in directions:
        no_edits[f"all {pair}"] = _rate([g for _, g in pairs if g.pair == pair])
    return CalibrationReport(
        reviewers=reviewers,
        reviewed_on=dates[0],
        agreement=agreement,
        no_edits=no_edits,
        accepted_with_serious_errors=accepted_with_serious_errors([g for _, g in pairs]),
    )


def _number(value: float | None, digits: int = 2) -> str:
    return "–" if value is None else f"{value:.{digits}f}"


def _interval(interval: tuple[float, float] | None, digits: int = 2) -> str:
    return "–" if interval is None else f"[{interval[0]:.{digits}f}, {interval[1]:.{digits}f}]"


def render_report(report: CalibrationReport) -> str:
    """The report as Markdown tables."""
    names = set(report.reviewers.values())
    if len(names) == 1:
        lines = [f"Reviewer {names.pop()}, {report.reviewed_on}."]
    else:
        lines = [
            f"Reviewers, {report.reviewed_on}:",
            *(f"- {pair.replace('->', '→')}: {name}" for pair, name in report.reviewers.items()),
            "",
            "The `all` row mixes reviewers.",
        ]
    lines += [
        "",
        "| Scope | Segments | Spearman (MQM) | 95% interval | Judge major+ | Reviewer major+ "
        "| Both | Precision | Recall | κ severity | κ quadratic |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for scope, a in report.agreement.items():
        lines.append(
            f"| {scope.replace('->', '→')} | {a.segments} | {_number(a.spearman)} "
            f"| {_interval(a.spearman_interval)} | {a.judge_serious} | {a.reviewer_serious} "
            f"| {a.both_serious} | {_number(a.precision)} | {_number(a.recall)} "
            f"| {_number(a.kappa)} | {_number(a.weighted_kappa)} |"
        )
    lines += [
        "",
        "| Outputs | Accepted with no edits | Segments | Rate | 95% Wilson interval |",
        "|---|---|---|---|---|",
    ]
    for scope, rate in report.no_edits.items():
        lines.append(
            f"| {scope.replace('->', '→')} | {rate.accepted} | {rate.segments} "
            f"| {rate.rate:.0%} | {_interval(rate.interval)} |"
        )
    if report.accepted_with_serious_errors:
        lines += [
            "",
            "Accepted with no edits but graded with a major or critical error: "
            + ", ".join(report.accepted_with_serious_errors),
        ]
    return "\n".join(lines) + "\n"
