"""Naturalize guard (PAR-220): keep a rewrite only if L1 gates and L2 terms still pass.

Pure and fast: no model call and no I/O. Each check compares the rewrite with the draft,
both against the same source, so a problem the draft already had never rejects the
rewrite (the draft would be kept anyway, and it is no better), but the same problem made
worse does.

- **L1** (`scoring.gates.run_gates`): a gate counts against the rewrite when its
  document-level result for the rewrite failed (``passed is False``) with evidence the
  draft's result for that gate lacks. Evidence is counted by ``(kind, text)``, not by
  ``segment_index``: draft and rewrite are aligned to the source separately, and the
  scoring units can differ. Counting (not a set) means a second lost ``{name}`` is new
  evidence. A gate that did not run (``passed is None``) never rejects. An already-short
  draft (omission's ``short`` evidence) made shorter still fails omission.
- **negation**, draft against rewrite: the gate only looks at the source's negations, so
  a negation the rewrite adds ("covers" -> "does not cover") or drops is caught here by
  counting negations in the two target texts (`scoring.gates.negations`).
- **length**: a rewrite under half its draft's length (a fragment, a placeholder) or well
  over it (a merged sentence, an added remark) is rejected.
- **L2** hits as translation scoring's adherence counts them (`scoring.terminology.
  adherence_report`) and as the pipeline's own post-check counts them
  (`pipeline.term_checker.check_terms_detailed`, which blanks longer glossary targets):
  an expected term the draft hits by either count must stay hit by that count. Forbidden
  variants with `check_terms_detailed` over the document's terms, so a variant of another
  sentence's term is caught too.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from functools import partial

from parlance.glossary.term_checker import check_terms_detailed
from parlance.models import GlossaryTerm
from parlance.profiles import LanguageProfile
from parlance.scoring.gates import gate_input, negations, run_gates
from parlance.scoring.models import GateName
from parlance.scoring.terminology import adherence_report

TERMS_LOST = "terms"  # an expected term the draft hit is not hit by the rewrite
FORBIDDEN_USED = "forbidden"  # the rewrite uses a forbidden variant the draft did not
NEGATION_CHANGED = "negation"  # the rewrite adds or drops a negation (the gate's name)
LENGTH_CHANGED = "length"  # the rewrite is far shorter or longer than its draft
GUARD_ERROR = "guard_error"  # a check raised; the draft is kept (set by the pipeline)
# Accepted rewrites all dropped: together they make the whole text worse than the drafts
# (reason ``document:<gate>`` or ``document:terms``; set by the pipeline).
DOCUMENT_WORSE = "document"

# A rewrite keeps at least this share of its draft's length (non-space characters).
MIN_LENGTH_RATIO = 0.5
# ... and adds at most this share, or `MAX_ADDED_CHARACTERS`, whichever is more: a short
# draft may gain a polite word without that counting as new content.
MAX_LENGTH_RATIO = 1.5
MAX_ADDED_CHARACTERS = 12

SHORT_EVIDENCE = frozenset({"short translation", "short paragraph"})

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
    document_terms: Sequence[GlossaryTerm] | None = None,
) -> GuardVerdict:
    """Compare ``rewrite`` with ``draft``, both against ``source`` (one segment).

    Rejected for each L1 gate (`scoring.gates.run_gates`) that fails on the rewrite with
    evidence the draft did not have (the reason is the gate's name), for a negation added
    or dropped against the draft (`NEGATION_CHANGED`), for a length far from the draft's
    (`LENGTH_CHANGED`), for any of ``expected_terms`` the draft hits and the rewrite does
    not (`TERMS_LOST`), or for a forbidden variant of any of ``document_terms`` (default:
    ``expected_terms``) the draft did not use (`FORBIDDEN_USED`). ``glossary`` is the
    direction's whole glossary, used to blank longer target terms as scoring does.
    Reasons are sorted and unique; the rewrite is accepted exactly when there are none.
    """
    reasons: set[str] = set(worse_gates(source, draft, rewrite, source_profile, target_profile))
    if _negation_changed(draft, rewrite, target_profile):
        reasons.add(NEGATION_CHANGED)
    if _length_changed(draft, rewrite):
        reasons.add(LENGTH_CHANGED)
    forbidden_terms = expected_terms if document_terms is None else document_terms
    terms_of = partial(
        _terms,
        source_profile=source_profile,
        target_profile=target_profile,
        expected_terms=expected_terms,
        forbidden_terms=forbidden_terms,
        glossary=glossary,
    )
    draft_terms, rewrite_terms = terms_of(draft), terms_of(rewrite)
    if draft_terms.adherence - rewrite_terms.adherence or draft_terms.hit - rewrite_terms.hit:
        reasons.add(TERMS_LOST)
    if rewrite_terms.forbidden - draft_terms.forbidden:
        reasons.add(FORBIDDEN_USED)
    ordered = tuple(sorted(reasons))
    return GuardVerdict(accepted=not ordered, reasons=ordered)


def worse_gates(
    source: str,
    draft: str,
    rewrite: str,
    source_profile: LanguageProfile,
    target_profile: LanguageProfile,
) -> list[GateName]:
    """The gates that fail on ``rewrite`` with evidence the draft's result lacks.

    Used per segment by `check_rewrite` and on the whole text by the pipeline, which
    catches a value moved between segments by the draft and then dropped by a rewrite.
    """
    before = _gate_evidence(source, draft, source_profile, target_profile)
    after = _gate_evidence(source, rewrite, source_profile, target_profile)
    worse = []
    for gate, evidence in after.items():
        if evidence is None:
            continue
        old = before.get(gate) or Counter()
        shorter_still = (
            gate == "omission" and bool(SHORT_EVIDENCE & {kind for kind, _ in old})
        ) and _size(rewrite) < _size(draft)
        if evidence - old or shorter_still:
            worse.append(gate)
    return worse


def _gate_evidence(
    source: str, target: str, source_profile: LanguageProfile, target_profile: LanguageProfile
) -> dict[GateName, Counter[Evidence] | None]:
    """Each gate's document-level evidence when it failed; None when it passed or not run."""
    run = run_gates(gate_input(source, target, source_profile, target_profile))
    return {
        result.gate: Counter((e.kind, e.text) for e in result.evidence)
        if result.passed is False
        else None
        for result in run.document
    }


def _negation_changed(draft: str, rewrite: str, profile: LanguageProfile) -> bool:
    """True when the rewrite has more negations proper than the draft has negations
    (including the words that render one, `weak`), or fewer of those than the draft has
    negations proper: rephrasing "not more than" as "at most" is fine either way."""
    draft_proper = len(negations(draft, profile))
    draft_any = len(negations(draft, profile, translation=True))
    rewrite_proper = len(negations(rewrite, profile))
    rewrite_any = len(negations(rewrite, profile, translation=True))
    return rewrite_proper > draft_any or rewrite_any < draft_proper


def _size(text: str) -> int:
    """Length without whitespace (Thai and Japanese do not separate words)."""
    return sum(1 for character in text if not character.isspace())


def _length_changed(draft: str, rewrite: str) -> bool:
    before, after = _size(draft), _size(rewrite)
    if after < before * MIN_LENGTH_RATIO:
        return True
    return after > max(before * MAX_LENGTH_RATIO, before + MAX_ADDED_CHARACTERS)


@dataclass(frozen=True)
class _Terms:
    adherence: set[str]  # expected term ids hit as scoring counts them
    hit: set[str]  # expected term ids hit as the pipeline's post-check counts them
    forbidden: set[str]  # term ids whose forbidden variant the text uses


def _terms(
    text: str,
    *,
    source_profile: LanguageProfile,
    target_profile: LanguageProfile,
    expected_terms: Sequence[GlossaryTerm],
    forbidden_terms: Sequence[GlossaryTerm],
    glossary: Sequence[GlossaryTerm],
) -> _Terms:
    adherence = adherence_report(
        expected_terms,
        text,
        glossary=glossary,
        expected_ids={term.term_id for term in expected_terms},
        source=source_profile,
        target=target_profile,
    ).hit
    strict = check_terms_detailed(list(expected_terms), text, target_profile, glossary=glossary)
    forbidden = check_terms_detailed(
        list(forbidden_terms), text, target_profile, glossary=glossary
    ).report.forbidden_used
    return _Terms(set(adherence), set(strict.report.hit), set(forbidden))
