"""Naturalize guard (PAR-220): keep a rewrite only if L1 gates and L2 terms still pass.

CONTRACT. Agent B fills in the body; the signature and constants are fixed.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from parlance.models import GlossaryTerm
from parlance.profiles import LanguageProfile

TERMS_LOST = "terms"  # the rewrite hits fewer of the segment's expected terms than the draft
FORBIDDEN_USED = "forbidden"  # the rewrite uses a forbidden variant the draft did not


@dataclass(frozen=True)
class GuardVerdict:
    """Whether a segment's rewrite is kept, and why not (sorted reasons)."""

    accepted: bool
    reasons: tuple[str, ...] = ()


def check_rewrite(
    source: str,
    draft: str,
    rewrite: str,
    *,
    source_profile: LanguageProfile,
    target_profile: LanguageProfile,
    expected_terms: Sequence[GlossaryTerm],
    glossary: Sequence[GlossaryTerm],
) -> GuardVerdict:
    """Compare ``rewrite`` with ``draft``, both against ``source`` (one segment).

    Rejected for each L1 gate (`scoring.gates.run_gates`) that fails on the rewrite with
    evidence the draft did not have, for fewer hits on ``expected_terms`` than the draft
    (`TERMS_LOST`), or for a forbidden variant the draft did not use (`FORBIDDEN_USED`).
    """
    raise NotImplementedError
