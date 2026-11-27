"""The shared scoring fixtures in `tests/fixtures/scoring/pairs.jsonl` (PAR-197)."""

import json
from functools import cache
from typing import Any

from parlance.config import PROJECT_ROOT

PAIRS_FILE = PROJECT_ROOT / "tests" / "fixtures" / "scoring" / "pairs.jsonl"


@cache
def scoring_pairs() -> tuple[dict[str, Any], ...]:
    """Every fixture pair, in file order."""
    with PAIRS_FILE.open(encoding="utf-8") as lines:
        return tuple(json.loads(line) for line in lines if line.strip())


def pairs_expecting(key: str) -> list[dict[str, Any]]:
    """The pairs whose `expect` has ``key``."""
    return [pair for pair in scoring_pairs() if key in pair["expect"]]


def pair(pair_id: str) -> dict[str, Any]:
    """The fixture pair with this id."""
    return next(p for p in scoring_pairs() if p["id"] == pair_id)
