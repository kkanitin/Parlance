"""A tuning set and a held-out set drawn from a test set (PAR-199).

Quality tuning (PAR-198) changes prompts, context and models against a fixed **tuning
set**, and checks the result on a **held-out set** that tuning never looks at, so a
gain on one can be checked on the other.

- Tuning: ``tuning`` items per direction drawn from the M subset (`test_set.m.jsonl`).
- Held-out: ``held_out`` items per direction drawn from the full set minus M. Every item
  of a bilingual test set has a mirrored twin in the other direction with the same text,
  so an item is left out when its base id (the id without its ``-<from>-<to>`` suffix)
  is in M, or when its source or reference text equals any M item's source or reference.
  The held-out set therefore shares no item, source or reference text with S, M or the
  tuning set.

Both draws are seeded and stratified within each direction like the S/M subsets
(document, has expected terms, has a translation memory match). `write_split` writes
`test_set.tuning.jsonl` and `test_set.held_out.jsonl` next to the full set, copying the
original lines byte for byte, and records seed, hashes and the item ids in `split.json`,
so the same split can be carried over to a later version of the test set.
"""

import json
import random
import re
from collections.abc import Collection, Iterable, Mapping
from pathlib import Path
from typing import Any

from parlance.corpus.subset import (
    STRATA_DESCRIPTION,
    Stratum,
    _sha256,
    _targets,
    stratum,
    subset_path,
)
from parlance.eval.dataset import EvalItem, load_dataset

SPLIT_NAME = "split.json"
TUNING = "tuning"
HELD_OUT = "held_out"
DEFAULT_TUNING_PER_DIRECTION = 50
DEFAULT_HELD_OUT_PER_DIRECTION = 25
DEFAULT_SPLIT_SEED = 20261127
EXCLUSION_RULE = (
    "Held-out items are drawn from the full set minus M: an item is left out when its base "
    "id (the id without its -<from>-<to> suffix) is in M, or when its source or reference "
    "equals any M item's source or reference (whitespace-normalised)."
)
HELD_OUT_NOTE = "checked only at milestones, never during tuning"

_DIRECTION_SUFFIX = re.compile(r"-[a-z]{2,3}-[a-z]{2,3}$")


def base_id(item_id: str) -> str:
    """The id an item shares with its mirrored twin (``life-act-s01-en-th`` -> ``life-act-s01``)."""
    return _DIRECTION_SUFFIX.sub("", item_id)


def _text(text: str) -> str:
    return " ".join(text.split())


def _texts(items: Iterable[EvalItem]) -> set[str]:
    return {_text(t) for item in items for t in (item.source, item.reference)}


def held_out_pool(full: list[EvalItem], excluded: list[EvalItem]) -> list[EvalItem]:
    """The items of ``full`` that share no item, base id or text with ``excluded``."""
    ids = {base_id(item.id) for item in excluded}
    texts = _texts(excluded)
    return [
        item
        for item in full
        if base_id(item.id) not in ids
        and _text(item.source) not in texts
        and _text(item.reference) not in texts
    ]


def _directions(items: list[EvalItem]) -> list[str]:
    return list(dict.fromkeys(item.pair_label for item in items))


def stratified_draw(
    items: list[EvalItem],
    per_direction: int,
    rng: random.Random,
    memory_hits: Collection[str] = (),
) -> list[EvalItem]:
    """``per_direction`` items of each direction, proportional to its strata (at least one
    per stratum), in test-set order."""
    chosen: set[str] = set()
    for direction in _directions(items):
        members = [item for item in items if item.pair_label == direction]
        if per_direction > len(members):
            raise ValueError(
                f"{direction}: asked for {per_direction} items, only {len(members)} available"
            )
        strata: dict[Stratum, list[EvalItem]] = {}
        for item in members:
            strata.setdefault(stratum(item, memory_hits), []).append(item)
        if per_direction < len(strata):
            raise ValueError(
                f"{direction}: {per_direction} items cannot cover its {len(strata)} strata "
                f"({STRATA_DESCRIPTION})"
            )
        targets = _targets({key: len(group) for key, group in strata.items()}, per_direction)
        for key, group in strata.items():
            chosen.update(item.id for item in rng.sample(group, targets[key]))
    return [item for item in items if item.id in chosen]


def tuning_split(
    full: list[EvalItem],
    m_items: list[EvalItem],
    *,
    tuning: int = DEFAULT_TUNING_PER_DIRECTION,
    held_out: int = DEFAULT_HELD_OUT_PER_DIRECTION,
    seed: int = DEFAULT_SPLIT_SEED,
    memory_hits: Collection[str] = (),
) -> dict[str, list[EvalItem]]:
    """The tuning set (from M) and the held-out set (from the full set minus M)."""
    if tuning < 1 or held_out < 1:
        raise ValueError(f"set sizes must be at least 1, got tuning={tuning}, held-out={held_out}")
    full_ids = {item.id for item in full}
    if missing := [item.id for item in m_items if item.id not in full_ids]:
        raise ValueError(f"M has items the full set does not: {missing[:3]}")
    rng = random.Random(seed)  # noqa: S311 - seeded, reproducible sampling; not security
    tuning_items = stratified_draw(m_items, tuning, rng, memory_hits)
    pool = held_out_pool(full, m_items)
    held_out_items = stratified_draw(pool, held_out, rng, memory_hits)
    return {TUNING: tuning_items, HELD_OUT: held_out_items}


def _ids_by_direction(items: list[EvalItem]) -> dict[str, list[str]]:
    return {
        direction: [item.id for item in items if item.pair_label == direction]
        for direction in _directions(items)
    }


def write_split(
    test_set: Path,
    m_set: Path,
    *,
    tuning: int = DEFAULT_TUNING_PER_DIRECTION,
    held_out: int = DEFAULT_HELD_OUT_PER_DIRECTION,
    seed: int = DEFAULT_SPLIT_SEED,
    memory_hits: Collection[str] = (),
    memory: Mapping[str, Any] | None = None,
) -> list[Path]:
    """Write ``test_set.tuning.jsonl`` and ``test_set.held_out.jsonl`` and record them in
    split.json. ``memory`` describes how ``memory_hits`` were found."""
    full = load_dataset(test_set)
    m_items = load_dataset(m_set)
    lines = {
        json.loads(line)["id"]: line
        for line in test_set.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }
    sets = tuning_split(
        full, m_items, tuning=tuning, held_out=held_out, seed=seed, memory_hits=memory_hits
    )
    record: dict[str, Any] = {
        "source": test_set.name,
        "source_sha256": _sha256(test_set),
        "source_items": len(full),
        "drawn_from": {
            TUNING: {"file": m_set.name, "sha256": _sha256(m_set), "items": len(m_items)},
            HELD_OUT: {"file": test_set.name, "minus": m_set.name, "rule": EXCLUSION_RULE},
        },
        "seed": seed,
        "strata": f"within each direction: {STRATA_DESCRIPTION.removeprefix('direction, ')}",
        "translation_memory": {**(memory or {}), "items_with_a_match": len(memory_hits)},
        "sets": {},
    }
    written = []
    for name, chosen in sets.items():
        path = subset_path(test_set, name)
        path.write_text(
            "".join(lines[item.id] + "\n" for item in chosen), encoding="utf-8", newline="\n"
        )
        record["sets"][name] = {
            "file": path.name,
            "items": len(chosen),
            "sha256": _sha256(path),
            "ids": _ids_by_direction(chosen),
        }
        written.append(path)
    record["sets"][HELD_OUT]["note"] = HELD_OUT_NOTE
    (test_set.parent / SPLIT_NAME).write_text(
        json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    return written


def split_info(test_set: Path) -> dict[str, Any] | None:
    """What split.json says about ``test_set`` (same keys as `subset_info`, plus
    ``split: True`` and the set's note); None when it is not a recorded split set."""
    record_path = test_set.parent / SPLIT_NAME
    if not record_path.exists():
        return None
    record = json.loads(record_path.read_text(encoding="utf-8"))
    for name, entry in record.get("sets", {}).items():
        if entry.get("file") == test_set.name:
            info: dict[str, Any] = {
                "name": name,
                "split": True,
                "items": entry["items"],
                "of": record["source_items"],
                "source": record["source"],
                "seed": record["seed"],
                "strata": record["strata"],
                "matches_record": _sha256(test_set) == entry["sha256"],
            }
            if "note" in entry:
                info["note"] = entry["note"]
            return info
    return None
