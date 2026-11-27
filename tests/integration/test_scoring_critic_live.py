"""critique.v2 on a real critic model: literal output gets more translationese (PAR-194).

Paid (two calls on `PARLANCE_CRITIC_MODEL`, a few cents) and needs that provider's API
key, so it is never run by default or in CI. Run by hand with:

    uv run pytest -m live_llm -s tests/integration/test_scoring_critic_live.py

It prints each fixture's annotations; the counts are recorded in the PAR-194 ticket.
"""

import pytest

from parlance.config import get_settings
from parlance.pipeline.factory import build_critic
from parlance.profiles.registry import get_profile
from parlance.scoring.alignment import align, scoring_units
from tests.scoring_fixtures import pair, pairs_expecting

pytestmark = pytest.mark.live_llm


def _fixture(kind: str) -> str:
    """The id of the fixture whose `expect.translationese` is ``kind``."""
    return str(
        next(
            p["id"]
            for p in pairs_expecting("translationese")
            if p["expect"]["translationese"] == kind
        )
    )


def _translationese(pair_id: str) -> int:
    fixture = pair(pair_id)
    source = get_profile(fixture["source_lang"])
    target = get_profile(fixture["target_lang"])
    alignment = align(fixture["source"], fixture["translation"], source, target)
    pairs = [
        (
            source.sentence_separator.join(alignment.source[i].text for i in unit.source_indices),
            target.sentence_separator.join(alignment.target[j].text for j in unit.target_indices),
        )
        for unit in scoring_units(alignment)
    ]
    critique = build_critic(get_settings(), "v2").critique(
        pairs, source, target, source.default_locale, target.default_locale
    )
    assert critique.parsed, critique.warnings
    errors = [error for segment in critique.errors for error in segment]
    print(f"\n{pair_id}: {len(errors)} annotation(s), {critique.dropped} dropped, "
          f"cost {critique.usage.cost_usd}")  # fmt: skip
    for error in errors:
        print(f"  {error.category}/{error.subtype or '-'} {error.severity}: {error.span!r}")
    return sum(error.subtype == "translationese" for error in errors)


def test_literal_translation_gets_more_translationese_than_a_natural_one() -> None:
    literal = _translationese(_fixture("literal"))
    natural = _translationese(_fixture("natural"))
    assert literal > 0
    assert literal > natural
