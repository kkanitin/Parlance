"""Measure the fact check on the public test sets (PAR-159).

Two questions, both offline and deterministic, so a unit test re-checks the committed
results:

* **False positives.** Every item of each public test set is checked as written: its
  source against its human reference, in the item's direction. The check is not
  symmetric (a calendar issue is raised on a Thai translation only), so each direction
  is reported on its own. Every flagged item carries a committed label: a false
  positive, or a real error in the reference.
* **Seeded errors.** One error is injected into the reference of every item that
  passes the check and can take that error, and the item is checked again. Since the
  clean reference passed, any issue on the changed one is the error caught. The kinds:

  * ``wrong-digit``: one digit inside a fact becomes another digit of the same script.
  * ``be-year-unconverted``: a Buddhist Era year (2400 to 2700) in a Thai reference is
    replaced by its Common Era year, digits only, in the same script, any พ.ศ. marker
    kept: what a translation that copied the source's year would write.
  * ``dropped-amount``: an amount (a number with a currency) is cut from the reference.

  The comparison is by distinct value, so an error is missed when the changed value is
  still on both sides (the same amount twice, a new digit that equals another value).
  Misses are listed, not avoided.
"""

import csv
import json
import random
import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from parlance.fact_check.check import check_facts
from parlance.profiles import get_profile
from parlance.profiles.facts import Fact, prepare

DATASETS = ("v0.1", "v0.2", "ja-v0.1", "vi-v0.1", "th-fleurs-v0.1")
# v0.2 is v0.1 after review, mostly the same pairs: the pooled catch rate counts one.
POOLED = ("v0.2", "ja-v0.1", "vi-v0.1", "th-fleurs-v0.1")
SEED = 159
MAX_FALSE_POSITIVE_SHARE = 0.02
MIN_CATCH_RATE = 0.95
LABELS_FILE = "labels.csv"
RESULTS_FILE = "results.json"
LABELLED_BY = "an LLM (Claude Opus 5.5), not a native speaker"
REASON_SEPARATOR = " | "
BUDDHIST_ERA_OFFSET = 543
BE_FIRST, BE_LAST = 2400, 2700
CONTEXT = 25  # characters either side of a missed error, in results.json

Label = Literal["false-positive", "reference-error"]
LABELS: tuple[Label, ...] = ("false-positive", "reference-error")
ErrorKind = Literal["wrong-digit", "be-year-unconverted", "dropped-amount"]
ERROR_KINDS: tuple[ErrorKind, ...] = ("wrong-digit", "be-year-unconverted", "dropped-amount")


class Item(BaseModel):
    """The fields of a test set item the fact check needs."""

    id: str
    source_lang: str
    target_lang: str
    source: str
    reference: str


class FlaggedItem(BaseModel):
    dataset: str
    item_id: str
    source_lang: str
    target_lang: str
    issue_kinds: list[str]
    reasons: list[str]
    label: Label
    note: str


class DirectionResult(BaseModel):
    dataset: str
    source_lang: str
    target_lang: str
    items: int
    items_with_facts: int  # a fact on either side
    flagged: int
    false_positives: int
    reference_errors: int
    false_positive_issues: dict[str, int]  # issue kind -> issues on false-positive items


class SeededMiss(BaseModel):
    item_id: str
    before: str  # the changed stretch of the reference and some context, as it was
    after: str  # and as it was checked


class SeededResult(BaseModel):
    dataset: str
    error_kind: ErrorKind
    eligible: int  # passing items that can take the error
    caught: int
    misses: list[SeededMiss]


class FactCheckResults(BaseModel):
    seed: int
    target: str
    labelled_by: str
    directions: list[DirectionResult]
    flagged: list[FlaggedItem]
    seeded: list[SeededResult]


class LabelError(ValueError):
    """The committed labels do not match the items the check flags."""


def read_items(path: Path) -> list[Item]:
    lines = path.read_text(encoding="utf-8").splitlines()
    items = [Item.model_validate(json.loads(line)) for line in lines if line.strip()]
    return sorted(items, key=lambda item: item.id)


def _ok(item: Item, reference: str) -> bool:
    source, target = get_profile(item.source_lang), get_profile(item.target_lang)
    return check_facts(item.source, reference, source, target).ok


# --- seeded errors ---------------------------------------------------------------------

# (start, end, replacement) in the reference: one way to inject the error.
Edit = tuple[int, int, str]


def _hard_facts(item: Item) -> list[Fact]:
    return [fact for fact in get_profile(item.target_lang).find_facts(item.reference) if fact.hard]


def _with_value(digits: str, value: int) -> str:
    """``value`` written in the script of ``digits`` (Thai, full-width or ASCII)."""
    zero = ord(digits[0]) - unicodedata.decimal(digits[0])
    return "".join(chr(zero + int(char)) for char in str(value))


def _wrong_digit_edits(item: Item, rng: random.Random) -> list[Edit]:
    positions = [
        index
        for fact in _hard_facts(item)
        for index in range(fact.start, fact.end)
        if item.reference[index].isdecimal()
    ]
    if not positions:
        return []
    index = rng.choice(positions)
    char = item.reference[index]
    value = unicodedata.decimal(char)
    new = rng.choice([digit for digit in range(10) if digit != value])
    return [(index, index + 1, chr(ord(char) - value + new))]


_FOUR_DIGITS = re.compile(r"(?<!\d)\d{4}(?!\d)")


def _be_year_edits(item: Item, rng: random.Random) -> list[Edit]:
    if item.target_lang != "th":
        return []
    prepared = prepare(item.reference)  # same length: offsets hold in the reference
    years = [
        (match.start(), match.end(), int(match.group()))
        for fact in _hard_facts(item)
        if fact.kind in ("date", "year")
        for match in _FOUR_DIGITS.finditer(prepared, fact.start, fact.end)
        if BE_FIRST <= int(match.group()) <= BE_LAST
    ]
    if not years:
        return []
    start, end, year = rng.choice(years)
    common_era = _with_value(item.reference[start:end], year - BUDDHIST_ERA_OFFSET)
    return [(start, end, common_era)]


def _dropped_amount_edits(item: Item, rng: random.Random) -> list[Edit]:
    amounts = [fact for fact in _hard_facts(item) if fact.kind == "amount"]
    if not amounts:
        return []
    fact = rng.choice(amounts)
    return [(fact.start, fact.end, "")]


_SEEDERS: dict[ErrorKind, Callable[[Item, random.Random], list[Edit]]] = {
    "wrong-digit": _wrong_digit_edits,
    "be-year-unconverted": _be_year_edits,
    "dropped-amount": _dropped_amount_edits,
}


def seed_error(item: Item, kind: ErrorKind, rng: random.Random) -> tuple[str, Edit] | None:
    """The reference with one ``kind`` error and the edit made, or None if it cannot take it."""
    edits = _SEEDERS[kind](item, rng)
    if not edits:
        return None
    start, end, replacement = edits[0]
    return item.reference[:start] + replacement + item.reference[end:], edits[0]


def measure_seeded(dataset: str, passing: list[Item], kind: ErrorKind) -> SeededResult:
    """Seed one ``kind`` error into each item of ``passing`` (references the check passes)."""
    rng = random.Random(f"{SEED}:{dataset}:{kind}")  # noqa: S311 - a seeded draw, not a secret
    eligible = caught = 0
    misses: list[SeededMiss] = []
    for item in passing:
        seeded = seed_error(item, kind, rng)
        if seeded is None:
            continue
        reference, (start, end, replacement) = seeded
        eligible += 1
        if not _ok(item, reference):
            caught += 1
        else:
            left, right = max(0, start - CONTEXT), end + CONTEXT
            misses.append(
                SeededMiss(
                    item_id=item.id,
                    before=item.reference[left:right],
                    after=reference[left : right - (end - start) + len(replacement)],
                )
            )
    return SeededResult(
        dataset=dataset, error_kind=kind, eligible=eligible, caught=caught, misses=misses
    )


# --- false positives -------------------------------------------------------------------


def read_labels(path: Path) -> dict[tuple[str, str], tuple[str, Label, str]]:
    """(dataset, item id) -> (reasons, label, note) from the committed labels."""
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    labels: dict[tuple[str, str], tuple[str, Label, str]] = {}
    for line, row in enumerate(rows, start=2):
        if row["labelled_by"] != LABELLED_BY:
            raise LabelError(f"{path}:{line}: labelled_by must be {LABELLED_BY!r}")
        label = row["label"]
        if label not in LABELS:
            raise LabelError(f"{path}:{line}: unknown label {label!r}")
        key = (row["dataset"], row["item_id"])
        if key in labels:
            raise LabelError(f"{path}:{line}: {key[1]} is labelled twice")
        labels[key] = (row["reasons"], label, row["note"])
    return labels


def measure_references(
    dataset: str,
    items: list[Item],
    labels: dict[tuple[str, str], tuple[str, Label, str]],
) -> tuple[list[DirectionResult], list[FlaggedItem]]:
    flagged: list[FlaggedItem] = []
    totals: dict[tuple[str, str], Counter[str]] = {}
    for item in items:
        direction = (item.source_lang, item.target_lang)
        counts = totals.setdefault(direction, Counter())
        source, target = get_profile(item.source_lang), get_profile(item.target_lang)
        report = check_facts(item.source, item.reference, source, target)
        counts["items"] += 1
        counts["items_with_facts"] += bool(report.source_facts or report.target_facts)
        if report.ok:
            continue
        reasons = report.reasons()
        labelled = labels.get((dataset, item.id))
        if labelled is None:
            raise LabelError(f"{dataset} {item.id} is flagged but has no label")
        if labelled[0] != REASON_SEPARATOR.join(reasons):
            raise LabelError(f"{dataset} {item.id}: the labelled reasons are not the current ones")
        _, label, note = labelled
        counts["flagged"] += 1
        counts[label] += 1
        if label == "false-positive":
            counts.update(f"issue:{issue.kind}" for issue in report.issues)
        flagged.append(
            FlaggedItem(
                dataset=dataset,
                item_id=item.id,
                source_lang=item.source_lang,
                target_lang=item.target_lang,
                issue_kinds=[issue.kind for issue in report.issues],
                reasons=reasons,
                label=label,
                note=note,
            )
        )
    directions = [
        DirectionResult(
            dataset=dataset,
            source_lang=source_lang,
            target_lang=target_lang,
            items=counts["items"],
            items_with_facts=counts["items_with_facts"],
            flagged=counts["flagged"],
            false_positives=counts["false-positive"],
            reference_errors=counts["reference-error"],
            false_positive_issues={
                key.removeprefix("issue:"): value
                for key, value in sorted(counts.items())
                if key.startswith("issue:")
            },
        )
        for (source_lang, target_lang), counts in totals.items()
    ]
    return directions, flagged


def measure(
    data_root: Path, labels_path: Path, datasets: Sequence[str] | None = None
) -> FactCheckResults:
    """Check every public test set's references and seed errors into them."""
    labels = read_labels(labels_path)
    directions: list[DirectionResult] = []
    flagged: list[FlaggedItem] = []
    seeded: list[SeededResult] = []
    for dataset in DATASETS if datasets is None else datasets:
        items = read_items(data_root / dataset / "test_set.jsonl")
        dataset_directions, dataset_flagged = measure_references(dataset, items, labels)
        directions += dataset_directions
        flagged += dataset_flagged
        flagged_ids = {item.item_id for item in dataset_flagged}
        passing = [item for item in items if item.id not in flagged_ids]
        seeded += [measure_seeded(dataset, passing, kind) for kind in ERROR_KINDS]
    unused = set(labels) - {(item.dataset, item.item_id) for item in flagged}
    if unused:
        raise LabelError(f"labels for items that are not flagged: {sorted(unused)}")
    return FactCheckResults(
        seed=SEED,
        target=f"at most {MAX_FALSE_POSITIVE_SHARE:.0%} of the items of each test set and "
        f"direction flagged as false positives; at least {MIN_CATCH_RATE:.0%} of each "
        "seeded error kind caught",
        labelled_by=LABELLED_BY,
        directions=directions,
        flagged=flagged,
        seeded=seeded,
    )


# --- report ----------------------------------------------------------------------------


def _share(found: int, total: int) -> str:
    return f"{found}/{total} ({found / total:.1%})" if total else "n/a"


def false_positives_within_target(results: FactCheckResults) -> bool:
    return all(d.false_positives <= MAX_FALSE_POSITIVE_SHARE * d.items for d in results.directions)


def catch_rates(results: FactCheckResults) -> dict[ErrorKind, tuple[int, int]]:
    """Error kind -> (caught, eligible) over the pooled datasets (v0.1 left out)."""
    rates: dict[ErrorKind, tuple[int, int]] = {}
    for kind in ERROR_KINDS:
        rows = [s for s in results.seeded if s.error_kind == kind and s.dataset in POOLED]
        rates[kind] = (sum(s.caught for s in rows), sum(s.eligible for s in rows))
    return rates


def catch_within_target(results: FactCheckResults) -> bool:
    return all(
        eligible and caught >= MIN_CATCH_RATE * eligible
        for caught, eligible in catch_rates(results).values()
    )


def render_tables(results: FactCheckResults) -> str:
    """The markdown tables of summary.md, generated so they cannot drift from the JSON."""
    lines = [
        "| Dataset | Direction | Items | With facts | Flagged | False positives | "
        "Reference errors |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    lines += [
        f"| {d.dataset} | {d.source_lang}→{d.target_lang} | {d.items} | "
        f"{d.items_with_facts} | {d.flagged} | {_share(d.false_positives, d.items)} | "
        f"{d.reference_errors} |"
        for d in results.directions
    ]
    within = "met" if false_positives_within_target(results) else "**not met**"
    lines += [
        "",
        f"False-positive target (at most {MAX_FALSE_POSITIVE_SHARE:.0%} per test set and "
        f"direction): {within}.",
        "",
        "| Dataset | " + " | ".join(ERROR_KINDS) + " |",
        "| --- | " + " | ".join("---:" for _ in ERROR_KINDS) + " |",
    ]
    for dataset in dict.fromkeys(s.dataset for s in results.seeded):
        rows = {s.error_kind: s for s in results.seeded if s.dataset == dataset}
        cells = [_share(rows[kind].caught, rows[kind].eligible) for kind in ERROR_KINDS]
        lines.append(f"| {dataset} | " + " | ".join(cells) + " |")
    totals = catch_rates(results)
    lines.append(
        "| **All but v0.1** | "
        + " | ".join(f"**{_share(*totals[kind])}**" for kind in ERROR_KINDS)
        + " |"
    )
    within = "met" if catch_within_target(results) else "**not met**"
    lines += [
        "",
        f"Seeded-error target (at least {MIN_CATCH_RATE:.0%} of each kind caught, all but "
        f"v0.1): {within}.",
    ]
    return "\n".join(lines) + "\n"


def write_results(results: FactCheckResults, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / RESULTS_FILE
    path.write_text(results.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")
    return path
