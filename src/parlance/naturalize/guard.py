"""Naturalize guard (PAR-220): keep a rewrite only if L1 gates and L2 terms still pass.

Pure and fast: no model call and no I/O. Each check compares the rewrite with the draft,
both against the same source, so a problem the draft already had never rejects the
rewrite (the draft would be kept anyway, and it is no better).

- **L1** (`scoring.gates.run_gates`): a gate counts against the rewrite when its
  document-level result for the rewrite failed (``passed is False``) with evidence the
  draft's result for that gate lacks. Evidence is compared by ``(kind, text)``, not by
  ``segment_index``: draft and rewrite are aligned to the source separately, and the
  scoring units can differ. A gate that did not run (``passed is None``) never rejects.
- **L2** hits as translation scoring's adherence counts them (`scoring.terminology.
  adherence_report`: `check_terms_detailed` per term, longer glossary terms that
  `renders_shorter` allows left unblanked). Forbidden variants with
  `pipeline.term_checker.check_terms_detailed` over the expected terms, since the
  adherence report does not carry them.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from parlance.models import GlossaryTerm
from parlance.pipeline.term_checker import check_terms_detailed
from parlance.profiles import LanguageProfile
from parlance.scoring.gates import gate_input, run_gates
from parlance.scoring.models import GateName
from parlance.scoring.terminology import adherence_report

TERMS_LOST = "terms"  # an expected term the draft hit is not hit by the rewrite
FORBIDDEN_USED = "forbidden"  # the rewrite uses a forbidden variant the draft did not

Evidence = tuple[str, str | None]  # a gate's evidence as compared: (kind, text)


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
    evidence the draft did not have (the reason is the gate's name), for any of
    ``expected_terms`` the draft hits and the rewrite does not (`TERMS_LOST`), or for a
    forbidden variant the draft did not use (`FORBIDDEN_USED`). ``glossary`` is the
    direction's whole glossary, used to blank longer target terms as scoring does.
    Reasons are sorted and unique; the rewrite is accepted exactly when there are none.
    """
    reasons: set[str] = set(_worse_gates(source, draft, rewrite, source_profile, target_profile))
    profiles = (source_profile, target_profile)
    draft_hits, draft_forbidden = _terms(draft, *profiles, expected_terms, glossary)
    rewrite_hits, rewrite_forbidden = _terms(rewrite, *profiles, expected_terms, glossary)
    if draft_hits - rewrite_hits:
        reasons.add(TERMS_LOST)
    if rewrite_forbidden - draft_forbidden:
        reasons.add(FORBIDDEN_USED)
    ordered = tuple(sorted(reasons))
    return GuardVerdict(accepted=not ordered, reasons=ordered)


def _worse_gates(
    source: str,
    draft: str,
    rewrite: str,
    source_profile: LanguageProfile,
    target_profile: LanguageProfile,
) -> list[GateName]:
    """The gates that fail on ``rewrite`` with evidence the draft's result lacks."""
    before = _gate_evidence(source, draft, source_profile, target_profile)
    after = _gate_evidence(source, rewrite, source_profile, target_profile)
    return [
        gate
        for gate, evidence in after.items()
        if evidence is not None and evidence - (before.get(gate) or set())
    ]


def _gate_evidence(
    source: str, target: str, source_profile: LanguageProfile, target_profile: LanguageProfile
) -> dict[GateName, set[Evidence] | None]:
    """Each gate's document-level evidence when it failed; None when it passed or not run."""
    run = run_gates(gate_input(source, target, source_profile, target_profile))
    return {
        result.gate: {(e.kind, e.text) for e in result.evidence} if result.passed is False else None
        for result in run.document
    }


def _terms(
    text: str,
    source_profile: LanguageProfile,
    target_profile: LanguageProfile,
    expected_terms: Sequence[GlossaryTerm],
    glossary: Sequence[GlossaryTerm],
) -> tuple[set[str], set[str]]:
    """The expected term ids ``text`` hits, and those it uses a forbidden variant of."""
    hits = adherence_report(
        expected_terms,
        text,
        glossary=glossary,
        expected_ids={term.term_id for term in expected_terms},
        source=source_profile,
        target=target_profile,
    ).hit
    forbidden = check_terms_detailed(
        list(expected_terms), text, target_profile, glossary=glossary
    ).report.forbidden_used
    return set(hits), set(forbidden)
