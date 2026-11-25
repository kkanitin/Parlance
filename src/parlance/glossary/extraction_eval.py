"""Measure glossary extraction on the public datasets (PAR-70).

For each dataset the extractor runs on that dataset's own aligned pairs: the test set
items in the glossary's direction plus ``translation_memory.csv``, duplicates kept once.

* **Recall at k:** the share of glossary terms whose source *and* target term both
  appear as one candidate in the top k. A glossary term and a candidate are the same
  term when the profile's ``term_pattern`` of one matches the other in full (so
  "claim" matches "claims"), on normalized text.
* **Precision at k** (v0.2 en→th only): from committed labels of the top candidates
  (``term`` / ``not-term`` / ``wrong-pairing``); a glossary of 22 to 28 terms cannot
  say whether a candidate it lacks is wrong.

Offline and deterministic, so the committed results are re-checked by a unit test.
"""

import csv
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from parlance.glossary.candidates import select_pairs
from parlance.glossary.extraction import Candidate, ExtractionOptions, extract_candidates
from parlance.glossary.importer import read_glossary_csv
from parlance.profiles import LanguageProfile, get_profile
from parlance.translation_memory.importer import read_memory_file

RECALL_AT = (25, 50, 100, 200)
PRECISION_AT = (10, 25, 50)
TARGET_K = 100
TARGET_RECALL = 0.70
# (dataset folder under data/public, measure the reverse direction too)
DATASETS = (
    ("v0.2", True),
    ("ja-v0.1", False),
    ("vi-v0.1", False),
    ("th-fleurs-v0.1", False),
)
LABELLED = ("v0.2", "en", "th")  # the direction whose top candidates are labelled
LABELS_FILE = "labels.csv"
RESULTS_FILE = "results.json"
Label = Literal["term", "not-term", "wrong-pairing"]
LABELS: tuple[Label, ...] = ("term", "not-term", "wrong-pairing")


class TermRank(BaseModel):
    source_term: str
    target_term: str
    rank: int | None  # 1-based rank of the candidate that matches both terms; None = absent


class DirectionResult(BaseModel):
    dataset: str
    source_lang: str
    target_lang: str
    pairs: int
    glossary_terms: int
    candidates: int
    recall: dict[str, int]  # "k" -> glossary terms found in the top k
    terms: list[TermRank]


class PrecisionResult(BaseModel):
    dataset: str
    source_lang: str
    target_lang: str
    labelled_by: str
    labelled: int
    counts: dict[str, int]  # label -> candidates in the labelled top
    precision: dict[str, int]  # "k" -> candidates labelled "term" in the top k


class ExtractionResults(BaseModel):
    options: ExtractionOptions
    target: str
    directions: list[DirectionResult]
    precision: PrecisionResult | None


def dataset_pairs(
    root: Path,
) -> tuple[str, str, list[tuple[str, str]], list[tuple[str, str]]]:
    """(source_lang, target_lang, pairs, glossary term pairs) in the glossary's direction."""
    glossary = read_glossary_csv(root / "glossary.csv")
    source_lang, target_lang = glossary[0].source_lang, glossary[0].target_lang
    pairs: dict[tuple[str, str], None] = {}
    for line in (root / "test_set.jsonl").read_text(encoding="utf-8").splitlines():
        item = json.loads(line)
        if (item["source_lang"], item["target_lang"]) == (source_lang, target_lang):
            pairs.setdefault((item["source"], item["reference"]))
    memory = read_memory_file(root / "translation_memory.csv")
    domain = glossary[0].domain
    for pair in select_pairs(memory, source_lang, target_lang, domain).pairs:
        pairs.setdefault(pair)
    terms = [
        (t.source_term, t.target_term)
        for t in glossary
        if (t.source_lang, t.target_lang) == (source_lang, target_lang)
    ]
    return source_lang, target_lang, list(pairs), terms


def same_term(profile: LanguageProfile, first: str, second: str) -> bool:
    """Whether the matcher would treat the two strings as one term."""
    first, second = profile.normalize(first), profile.normalize(second)
    return bool(
        profile.term_pattern(first).fullmatch(second)
        or profile.term_pattern(second).fullmatch(first)
    )


def _rank(
    term: tuple[str, str],
    candidates: list[Candidate],
    source: LanguageProfile,
    target: LanguageProfile,
) -> int | None:
    for rank, candidate in enumerate(candidates, start=1):
        if same_term(source, term[0], candidate.source_term) and same_term(
            target, term[1], candidate.target_term
        ):
            return rank
    return None


def measure_direction(
    dataset: str,
    *,
    source_lang: str,
    target_lang: str,
    pairs: list[tuple[str, str]],
    terms: list[tuple[str, str]],
    options: ExtractionOptions,
) -> tuple[DirectionResult, list[Candidate]]:
    source, target = get_profile(source_lang), get_profile(target_lang)
    candidates = extract_candidates(pairs, source, target, options)
    ranks = [_rank(term, candidates, source, target) for term in terms]
    result = DirectionResult(
        dataset=dataset,
        source_lang=source_lang,
        target_lang=target_lang,
        pairs=len(pairs),
        glossary_terms=len(terms),
        candidates=len(candidates),
        recall={
            str(k): sum(1 for rank in ranks if rank is not None and rank <= k) for k in RECALL_AT
        },
        terms=[
            TermRank(source_term=s, target_term=t, rank=rank)
            for (s, t), rank in zip(terms, ranks, strict=True)
        ],
    )
    return result, candidates


class LabelError(ValueError):
    """The committed labels do not match the candidates they label."""


def read_labels(path: Path, candidates: list[Candidate]) -> tuple[str, list[Label]]:
    """(labelled_by, labels in rank order); every row must match the candidate at its rank."""
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    labels: list[Label] = []
    labelled_by = {row["labelled_by"] for row in rows}
    if len(labelled_by) != 1:
        raise LabelError(f"{path}: expected one labelled_by value, got {sorted(labelled_by)}")
    for index, row in enumerate(rows):
        candidate = candidates[index]
        if int(row["rank"]) != index + 1 or (row["source_term"], row["target_term"]) != (
            candidate.source_term,
            candidate.target_term,
        ):
            raise LabelError(f"{path}:{index + 2}: does not match candidate {index + 1}")
        label = row["label"]
        if label not in LABELS:
            raise LabelError(f"{path}:{index + 2}: unknown label {label!r}")
        labels.append(label)
    return labelled_by.pop(), labels


def measure(
    data_root: Path, labels_path: Path | None, options: ExtractionOptions | None = None
) -> ExtractionResults:
    """Run every dataset (and direction) and, if given, score the labelled candidates."""
    options = options or ExtractionOptions()
    directions: list[DirectionResult] = []
    precision: PrecisionResult | None = None
    for dataset, both_ways in DATASETS:
        source_lang, target_lang, pairs, terms = dataset_pairs(data_root / dataset)
        runs = [(source_lang, target_lang, pairs, terms)]
        if both_ways:
            runs.append(
                (target_lang, source_lang, [(t, s) for s, t in pairs], [(t, s) for s, t in terms])
            )
        for run_source, run_target, run_pairs, run_terms in runs:
            result, candidates = measure_direction(
                dataset,
                source_lang=run_source,
                target_lang=run_target,
                pairs=run_pairs,
                terms=run_terms,
                options=options,
            )
            directions.append(result)
            if labels_path is not None and (dataset, run_source, run_target) == LABELLED:
                labelled_by, labels = read_labels(labels_path, candidates)
                precision = PrecisionResult(
                    dataset=dataset,
                    source_lang=run_source,
                    target_lang=run_target,
                    labelled_by=labelled_by,
                    labelled=len(labels),
                    counts={label: labels.count(label) for label in LABELS},
                    precision={
                        str(k): labels[:k].count("term") for k in PRECISION_AT if k <= len(labels)
                    },
                )
    return ExtractionResults(
        options=options,
        target=f"at least {TARGET_RECALL:.0%} of the v0.2 glossary terms in the top "
        f"{TARGET_K}, en→th and th→en",
        directions=directions,
        precision=precision,
    )


def target_reached(results: ExtractionResults) -> bool:
    v02 = [d for d in results.directions if d.dataset == "v0.2"]
    return bool(v02) and all(
        d.recall[str(TARGET_K)] >= TARGET_RECALL * d.glossary_terms for d in v02
    )


def _share(found: int, total: int) -> str:
    return f"{found}/{total} ({found / total:.0%})"


def render_tables(results: ExtractionResults) -> str:
    """The markdown tables of summary.md, generated so they cannot drift from the JSON."""
    lines = [
        "| Dataset | Direction | Pairs | Terms | "
        + " | ".join(f"Recall@{k}" for k in RECALL_AT)
        + " |",
        "| --- | --- | ---: | ---: | " + " | ".join("---:" for _ in RECALL_AT) + " |",
    ]
    for d in results.directions:
        cells = [_share(d.recall[str(k)], d.glossary_terms) for k in RECALL_AT]
        lines.append(
            f"| {d.dataset} | {d.source_lang}→{d.target_lang} | {d.pairs} | "
            f"{d.glossary_terms} | " + " | ".join(cells) + " |"
        )
    reached = "reached" if target_reached(results) else "**not reached**"
    lines += ["", f"Target ({results.target}): {reached}."]
    if results.precision is not None:
        p = results.precision
        lines += [
            "",
            "| Precision@k | " + " | ".join(p.precision) + " |",
            "| --- | " + " | ".join("---:" for _ in p.precision) + " |",
            f"| {p.dataset} {p.source_lang}→{p.target_lang} | "
            + " | ".join(_share(found, int(k)) for k, found in p.precision.items())
            + " |",
            "",
            f"Top {p.labelled} labelled by {p.labelled_by}: "
            + ", ".join(f"{count} {label}" for label, count in p.counts.items())
            + ".",
        ]
    return "\n".join(lines) + "\n"


def write_results(results: ExtractionResults, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / RESULTS_FILE
    path.write_text(results.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")
    return path
