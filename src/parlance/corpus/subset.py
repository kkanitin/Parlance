"""Smaller fixed versions of a test set: S and M next to the full set (PAR-96).

A full v0.2 run takes about an hour and USD 8; most runs don't need that
precision. `nested_subsets` draws seeded, stratified subsets that mirror the
full set (by direction, document, whether the item has expected terms and
whether translation memory finds a match for it),
with each smaller subset inside the next larger one. `write_subsets` writes
them next to the full set as `test_set.<name>.jsonl`, copying the original
lines byte for byte, and records seed, sizes and hashes in `subsets.json`.
`subset_info` lets an eval run recognise a subset and say so in its manifest
and summary, so a small run is never mistaken for the full set.

A subset can reliably show only bigger differences than the full set
(roughly: S ~3-4 chrF, M ~2, full ~1). Use the full set for published numbers.
"""

import hashlib
import json
import random
from collections.abc import Callable, Collection, Mapping
from pathlib import Path
from typing import Any

from parlance.eval.dataset import EvalItem, load_dataset
from parlance.eval.runner import eval_request
from parlance.models import Mode, TranslationRequest
from parlance.pipeline.modes import mode_variant
from parlance.pipeline.runner import PreparedTranslation

SUBSETS_NAME = "subsets.json"
STRATA_DESCRIPTION = "direction, document, has expected terms, has a translation memory match"

Stratum = tuple[str, str, bool, bool]


def stratum(item: EvalItem, memory_hits: Collection[str] = ()) -> Stratum:
    """The group an item is drawn from: direction, document, has expected terms, and
    whether translation memory finds a match (``memory_hits`` holds those item ids)."""
    return (item.pair_label, item.doc_id, bool(item.expected_terms), item.id in memory_hits)


def find_memory_hits(
    items: list[EvalItem], prepare: Callable[[TranslationRequest], PreparedTranslation]
) -> set[str]:
    """Ids of the items whose `full` prompt gets at least one translation memory example,
    exactly as an eval run retrieves them (same request, same leakage guard). ``prepare``
    is `TranslationPipeline.prepare`; no model is called."""
    full = mode_variant(Mode.FULL)
    return {item.id for item in items if prepare(eval_request(item, full)).memory}


def _proportional[Key](available: Mapping[Key, int], size: int) -> dict[Key, int]:
    """Split ``size`` over strata in proportion to ``available`` (largest remainder; ties
    in stratum order), never giving a stratum more than it has."""
    total = sum(available.values())
    quotas = {key: size * n / total if total else 0.0 for key, n in available.items()}
    counts = {key: int(q) for key, q in quotas.items()}
    by_remainder = sorted(available, key=lambda key: -(quotas[key] - int(quotas[key])))
    for key in by_remainder[: size - sum(counts.values())]:
        counts[key] += 1
    return counts


def _targets[Key](available: Mapping[Key, int], size: int) -> dict[Key, int]:
    """Proportional counts with at least one item from every non-empty stratum, taking
    the extra items from the strata with the most."""
    counts = _proportional(available, size)
    for key in [k for k, n in available.items() if n and not counts[k]]:
        donor = max(counts, key=lambda k: counts[k])
        counts[donor] -= 1
        counts[key] = 1
    return counts


def nested_subsets(
    items: list[EvalItem],
    sizes: Mapping[str, int],
    seed: int,
    memory_hits: Collection[str] = (),
) -> dict[str, list[EvalItem]]:
    """Seeded stratified subsets, smallest first, each inside the next.

    ``sizes`` maps a name to an item count, in increasing order (e.g. s=50, m=150).
    Each subset is proportional to the full set by stratum, with at least one item per
    stratum, and contains the smaller ones. Subsets keep test-set order.
    """
    strata: dict[Stratum, list[EvalItem]] = {}
    for item in items:
        strata.setdefault(stratum(item, memory_hits), []).append(item)
    counts = list(sizes.values())
    if counts != sorted(counts) or len(set(counts)) != len(counts):
        raise ValueError(f"subset sizes must increase, got {dict(sizes)}")
    if counts and counts[0] < len(strata):
        raise ValueError(
            f"the smallest subset needs at least {len(strata)} items (one per stratum: "
            f"{STRATA_DESCRIPTION}), got {counts[0]}"
        )
    if counts and counts[-1] > len(items):
        raise ValueError(f"subset sizes must be at most {len(items)}, got {counts[-1]}")

    # One seeded order per stratum; each subset takes the first items of it, so a larger
    # subset always contains the smaller ones. Each subset aims at counts proportional
    # to the full set; a stratum the smaller subset already over-filled keeps its items,
    # and the others share what is left in proportion to their shortfall.
    rng = random.Random(seed)  # noqa: S311 - seeded, reproducible sampling; not security
    order = {key: rng.sample(members, len(members)) for key, members in strata.items()}
    available = {key: len(members) for key, members in strata.items()}
    taken = dict.fromkeys(strata, 0)
    subsets: dict[str, list[EvalItem]] = {}
    for name, size in sizes.items():
        target = _targets(available, size)
        shortfall = {key: max(target[key] - taken[key], 0) for key in strata}
        added = _proportional(shortfall, size - sum(taken.values()))
        for key in strata:
            taken[key] += added[key]
        chosen = {item.id for key in strata for item in order[key][: taken[key]]}
        subsets[name] = [item for item in items if item.id in chosen]
    return subsets


def _sha256(path: Path) -> str:
    # Hash the LF bytes, so a CRLF checkout on Windows still matches the record.
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def subset_path(test_set: Path, name: str) -> Path:
    return test_set.with_name(f"{test_set.stem}.{name}{test_set.suffix}")


def write_subsets(
    test_set: Path,
    sizes: Mapping[str, int],
    seed: int,
    memory_hits: Collection[str] = (),
    memory: Mapping[str, Any] | None = None,
) -> list[Path]:
    """Write ``test_set.<name>.jsonl`` for each size and record them in subsets.json.

    ``memory`` describes how ``memory_hits`` were found (file, embedder, limit, min
    score), so the draw can be reproduced."""
    items = load_dataset(test_set)
    lines = {
        json.loads(line)["id"]: line
        for line in test_set.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }
    subsets = nested_subsets(items, sizes, seed, memory_hits)
    written = []
    record: dict[str, Any] = {
        "source": test_set.name,
        "source_sha256": _sha256(test_set),
        "source_items": len(items),
        "seed": seed,
        "strata": STRATA_DESCRIPTION,
        "translation_memory": {**(memory or {}), "items_with_a_match": len(memory_hits)},
        "subsets": {},
    }
    for name, chosen in subsets.items():
        path = subset_path(test_set, name)
        path.write_text(
            "".join(lines[item.id] + "\n" for item in chosen), encoding="utf-8", newline="\n"
        )
        record["subsets"][name] = {"file": path.name, "items": len(chosen), "sha256": _sha256(path)}
        written.append(path)
    (test_set.parent / SUBSETS_NAME).write_text(
        json.dumps(record, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return written


def subset_info(test_set: Path) -> dict[str, Any] | None:
    """What subsets.json (or split.json, PAR-199) says about ``test_set``; None when it is
    not a recorded subset or split set.

    ``matches_record`` is False when the file was changed after it was generated.
    """
    # Imported here: `corpus.split` builds on this module.
    from parlance.corpus.split import split_info  # noqa: PLC0415

    record_path = test_set.parent / SUBSETS_NAME
    if not record_path.exists():
        return split_info(test_set)
    record = json.loads(record_path.read_text(encoding="utf-8"))
    for name, entry in record.get("subsets", {}).items():
        if entry.get("file") == test_set.name:
            return {
                "name": name,
                "items": entry["items"],
                "of": record["source_items"],
                "source": record["source"],
                "seed": record["seed"],
                "strata": record["strata"],
                "matches_record": _sha256(test_set) == entry["sha256"],
            }
    return split_info(test_set)
