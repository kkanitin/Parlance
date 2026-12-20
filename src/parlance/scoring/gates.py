"""L1 hard gates (PAR-191): deterministic checks whose failure is critical.

Each gate checks the translation against the source per scoring unit (aligned group of
sentences, `scoring/alignment.py`) and for the whole document, and returns
`GateEvidence` per problem; a gate with no evidence passes.

- **facts**: numbers, amounts, percentages, currency, IDs/policy numbers and dates
  (`fact_check.check_facts`, PAR-156), including a Thai Buddhist Era year left
  unconverted either way (BE = CE + 543). As for the needs-review flag (PAR-160), a unit's
  missing or extra value counts only if the whole document has the same issue: the
  translation may have moved it to a neighbouring sentence. A document issue that no unit
  shows is reported for the document (`segment_index` None).
- **negation**: a unit whose source has a negation (`LanguageProfile.negations`) and
  whose translation has none ("ไม่คุ้มครอง" -> "covered").
- **identifiers**: clause references (Section 5 / มาตรา ๕ / 第五条 / Điều 5) compared like
  IDs, and words a Thai or Japanese source keeps as written (Latin-script names). Found by
  `LanguageProfile.find_references`, never by `find_facts`, so the fact check and the
  needs-review flag are unchanged. English and Vietnamese sources have no name rule.
- **omission**: an aligned group with no translation (a 1:0 bead) fails only when
  something confirms it, since a sentence-splitting artefact must not cap a correct
  document at 0: its paragraph or the whole translation is too short, or one of its
  facts is missing from the whole translation. A paragraph or document that is too short
  fails on its own.
- **format**: placeholders, markup, links, tables and code (`scoring/format_gate.py`).
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from parlance.fact_check.check import check_facts, compare_facts
from parlance.models import FactIssue, FactMention, FactReport
from parlance.profiles import LanguageProfile
from parlance.profiles.facts import Fact, prepare
from parlance.scoring.alignment import Alignment, ScoringUnit, align, scoring_units
from parlance.scoring.format_gate import format_evidence
from parlance.scoring.models import GATE_NAMES, GateEvidence, GateName, GateResult

NOT_RUN = "not run"


@dataclass(frozen=True)
class GateInput:
    """What the gates look at: both texts, their alignment and the scoring units."""

    source_text: str
    target_text: str
    source_profile: LanguageProfile
    target_profile: LanguageProfile
    alignment: Alignment
    units: Sequence[ScoringUnit]

    def unit_source(self, unit: ScoringUnit) -> str:
        sentences = [self.alignment.source[i].text for i in unit.source_indices]
        return self.source_profile.sentence_separator.join(sentences)

    def unit_target(self, unit: ScoringUnit) -> str:
        sentences = [self.alignment.target[j].text for j in unit.target_indices]
        return self.target_profile.sentence_separator.join(sentences)

    def unit_of_group(self, group: int) -> int:
        return next(n for n, unit in enumerate(self.units) if group in unit.groups)


@dataclass(frozen=True)
class GateRun:
    """Every gate's result for the document and for each scoring unit."""

    document: list[GateResult]
    units: list[list[GateResult]]


Gate = Callable[[GateInput], list[GateEvidence]]


def facts_gate(data: GateInput) -> list[GateEvidence]:
    """Missing, extra, currency and calendar issues (see the module docstring)."""
    return _compared(data, check_facts, _unconverted_dates)


def identifiers_gate(data: GateInput) -> list[GateEvidence]:
    """Clause references and kept words that the translation changed or lost."""

    def references(
        source: str, target: str, source_profile: LanguageProfile, target_profile: LanguageProfile
    ) -> FactReport:
        target_clauses = [f for f in target_profile.find_references(target) if f.kind == "clause"]
        written = prepare(target).casefold()
        kept = [
            fact
            for fact in source_profile.find_references(source)
            if fact.kind == "name" and fact.text.casefold() in written
        ]
        return compare_facts(source_profile.find_references(source), [*target_clauses, *kept])

    return _compared(data, references)


def negation_gate(data: GateInput) -> list[GateEvidence]:
    """Units whose source has a negation and whose translation has none.

    The translation may render a negation with a word that is not one ("fails to",
    "unable", "at least"): in the unit's own translation those count too (`weak`). It may
    also move the negation to a neighbouring sentence, so a negation proper in a
    neighbouring unit's translation counts (a `weak` word there does not: "up to" in the
    next sentence says nothing about this one).

    Measured on the public references (v0.2, ja-v0.1, vi-v0.1): at most 3 of 347 correct
    pairs per direction fail. Known miss: a negation dropped from a sentence that keeps a
    `weak` word (ไม่เกิน "not more than") passes; the MQM layer reports such errors.
    """
    evidence = []
    targets = [data.unit_target(unit) for unit in data.units]
    for number, unit in enumerate(data.units):
        if not unit.target_indices:
            continue  # the omission gate's business
        found = negations(data.unit_source(unit), data.source_profile)
        if not found:
            continue
        own = negations(targets[number], data.target_profile, translation=True)
        neighbours = [targets[i] for i in (number - 1, number + 1) if 0 <= i < len(targets)]
        if not own and not any(negations(text, data.target_profile) for text in neighbours):
            evidence.append(GateEvidence(kind="negation", segment_index=number, text=found[0]))
    return evidence


def omission_gate(data: GateInput) -> list[GateEvidence]:
    """Confirmed omissions and paragraphs or documents that are too short."""
    alignment = data.alignment
    document_facts = check_facts(
        data.source_text, data.target_text, data.source_profile, data.target_profile
    )
    missing = {
        tuple(issue.fact.values) for issue in document_facts.issues if issue.kind == "missing"
    }
    evidence = []
    for number, group in enumerate(alignment.groups):
        if not group.omitted:
            continue
        block = alignment.source[group.source_indices[0]].block_index
        source = data.source_profile.sentence_separator.join(
            alignment.source[i].text for i in group.source_indices
        )
        lost = any(
            tuple(sorted(f"{name}:{value}" for name, value in fact.keys)) in missing
            for fact in data.source_profile.find_facts(source)
            if fact.hard
        )
        if alignment.block_flags.get(block) == "short" or alignment.length_flag == "short" or lost:
            evidence.append(
                GateEvidence(kind="omitted", segment_index=data.unit_of_group(number), text=source)
            )
    short_blocks = sorted(b for b, flag in alignment.block_flags.items() if flag == "short")
    evidence.extend(
        GateEvidence(kind="short paragraph", segment_index=None, text=f"paragraph {b + 1}")
        for b in short_blocks
    )
    if alignment.length_flag == "short" and not short_blocks:
        evidence.append(GateEvidence(kind="short translation", segment_index=None))
    return evidence


def format_gate(data: GateInput) -> list[GateEvidence]:
    """Placeholders, markup, links, tables and code (`scoring/format_gate.py`, PAR-223)."""
    units = [(data.unit_source(unit), data.unit_target(unit)) for unit in data.units]
    return format_evidence(data.source_text, data.target_text, units)


GATES: dict[GateName, Gate] = {
    "facts": facts_gate,
    "negation": negation_gate,
    "identifiers": identifiers_gate,
    "omission": omission_gate,
    "format": format_gate,
}


def run_gates(data: GateInput, gates: dict[GateName, Gate] | None = None) -> GateRun:
    """Run every gate; a gate missing from ``gates`` is reported as not run."""
    chosen = GATES if gates is None else gates
    document: list[GateResult] = []
    units: list[list[GateResult]] = [[] for _ in data.units]
    for name in GATE_NAMES:
        gate = chosen.get(name)
        if gate is None:
            document.append(GateResult(gate=name, passed=None, reason=NOT_RUN))
            continue
        evidence = gate(data)
        document.append(GateResult(gate=name, passed=not evidence, evidence=evidence))
        for number, results in enumerate(units):
            own = [e for e in evidence if e.segment_index == number]
            results.append(GateResult(gate=name, passed=not own, evidence=own))
    return GateRun(document=document, units=units)


def negations(text: str, profile: LanguageProfile, *, translation: bool = False) -> list[str]:
    """The negations in ``text``; with ``translation``, also the words that render one.

    See `LanguageProfile.negations` for the ``neg`` and ``weak`` groups.
    """
    found = []
    for pattern in profile.negations():
        named = {"neg", "weak"} & set(pattern.groupindex)
        for match in pattern.finditer(text):
            if not named:
                found.append(match.group(0))
                continue
            groups = ("neg", "weak") if translation else ("neg",)
            found.extend(
                match.group(group)
                for group in groups
                if group in named and match.group(group) is not None
            )
    return found


Comparison = Callable[[str, str, LanguageProfile, LanguageProfile], FactReport]
Extra = Callable[[Sequence[Fact], Sequence[Fact]], list[FactIssue]]


def _compared(
    data: GateInput, compare: Comparison, extra: Extra | None = None
) -> list[GateEvidence]:
    """Evidence from a fact-style comparison per unit, checked against the document."""
    source_profile, target_profile = data.source_profile, data.target_profile
    document = compare(data.source_text, data.target_text, source_profile, target_profile)
    document_issues = list(document.issues)
    if extra is not None:
        document_issues += extra(
            source_profile.find_facts(data.source_text),
            target_profile.find_facts(data.target_text),
        )
    keys = {_issue_key(issue) for issue in document_issues}
    shown: set[tuple[str, tuple[str, ...]]] = set()
    evidence = []
    for number, unit in enumerate(data.units):
        if not unit.target_indices:
            continue  # an omitted unit's facts are the omission gate's evidence
        source, target = data.unit_source(unit), data.unit_target(unit)
        issues = list(compare(source, target, source_profile, target_profile).issues)
        if extra is not None:
            issues += extra(source_profile.find_facts(source), target_profile.find_facts(target))
        for issue in issues:
            key = _issue_key(issue)
            if issue.kind in ("missing", "extra") and key not in keys:
                continue  # moved to a neighbouring unit
            shown.add(key)
            evidence.append(_evidence(issue, number))
    evidence.extend(
        _evidence(issue, None) for issue in document_issues if _issue_key(issue) not in shown
    )
    return evidence


def _issue_key(issue: FactIssue) -> tuple[str, tuple[str, ...]]:
    return issue.kind, tuple(issue.fact.values)


def _evidence(issue: FactIssue, segment_index: int | None) -> GateEvidence:
    return GateEvidence(
        kind=f"{issue.kind} {issue.fact.kind}", segment_index=segment_index, text=issue.fact.text
    )


def _unconverted_dates(
    source_facts: Sequence[Fact], target_facts: Sequence[Fact]
) -> list[FactIssue]:
    """Target dates written in the source's other calendar without saying so.

    A date whose year may be in another calendar (an English "1 January 2569", read as
    BE 2569 and as 2569) has two readings. When the source date it matches has one, the
    translation copied the year instead of converting it. Language-neutral: the readings
    come from each profile's `FactRules`.
    """
    issues = []
    for fact in target_facts:
        days = {key for key in fact.keys if key[0] == "d"}
        if fact.kind != "date" or len(days) < 2:
            continue
        matched = [s for s in source_facts if s.kind == "date" and days & s.keys]
        if matched and all(len({k for k in s.keys if k[0] == "d"}) == 1 for s in matched):
            issues.append(
                FactIssue(
                    kind="calendar",
                    fact=FactMention.of(fact),
                    message=f"{fact.text}: year not converted to the translation's calendar",
                )
            )
    return issues


def gate_input(
    source_text: str,
    target_text: str,
    source_profile: LanguageProfile,
    target_profile: LanguageProfile,
    reference: Alignment | None = None,
) -> GateInput:
    """Align ``target_text`` to ``source_text`` and build the gates' input."""
    alignment = align(source_text, target_text, source_profile, target_profile)
    return GateInput(
        source_text=source_text,
        target_text=target_text,
        source_profile=source_profile,
        target_profile=target_profile,
        alignment=alignment,
        units=scoring_units(alignment, reference),
    )
