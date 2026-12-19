"""Regression gate (PAR-211): never ship a new critical error or a quality drop beyond noise.

The **accepted run** is the last version that was checked and kept. `accept` records it
in a committed file (default `docs/results/accepted-runs.json`), one entry per test set
(dataset sha256), with the run's text-free per-item scorecard rows (`ItemScores`), so the
gate works on any machine without the git-ignored `runs/` folder. Accepting is always an
explicit command.

`check` compares a scored run with the accepted entry for its test set (`run_compare`):

- **fail** when an item has an L1 gate failure the accepted run did not have (or the
  accepted run scored an item this run could not), or when the overall score drops by
  more than the noise threshold (default 3 points) in either direction;
- **refused** when there is no accepted run for the test set, the items differ, or the
  run was scored differently (`SCORING_FIELDS`: scoring method version, weights, MQM
  severity and terminology weights, critical cap, critic model and template, target
  locales, COMET), since the overall scores would not compare.

Offline: reads stored runs, makes no model call, and names items and gates by id only, so
it can run in the local CI block. The paid eval run that produces a new run is a separate,
manual step.
"""

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, field_validator

from parlance.config import PROJECT_ROOT
from parlance.eval.run_compare import (
    DEFAULT_NOISE_POINTS,
    RunComparison,
    RunMismatchError,
    ScoredRun,
    compare_runs,
)
from parlance.eval.scorecard import UNVERSIONED_SCORING_METHOD, ItemScores
from parlance.eval.significance import SignificanceConfig

ACCEPTED_RUNS = PROJECT_ROOT / "docs" / "results" / "accepted-runs.json"
# The scorecard.json settings that change a layer score or overall: two runs scored with
# different values do not compare. `scoring_method_version` is the scorer's own method
# (`scorecard.SCORING_METHOD_VERSION`); `critic_model` is None when the critic did not run.
# The number of judge repeats is not one: it changes the noise, not what is measured.
SCORING_FIELDS: tuple[str, ...] = (
    "scoring_method_version",
    "weights",
    "mqm_severity_weights",
    "terminology_weights",
    "critical_cap",
    "critic_model",
    "critique_template",
    "target_locale_overrides",
    "comet",
)


def scoring_basis(scorecard: Mapping[str, Any]) -> dict[str, Any]:
    """The `SCORING_FIELDS` of a run's scorecard.json.

    No target locale reads as none, and no scoring method version as version 1 (scored
    before the field existed).
    """
    basis = {name: scorecard.get(name) for name in SCORING_FIELDS}
    basis["target_locale_overrides"] = basis["target_locale_overrides"] or {}
    if basis["scoring_method_version"] is None:
        basis["scoring_method_version"] = UNVERSIONED_SCORING_METHOD
    return basis


def scoring_differences(a: Mapping[str, Any], b: Mapping[str, Any]) -> list[str]:
    """How two scoring bases differ, one line per field (empty when they compare)."""
    return [
        f"{name}: {a.get(name)} vs {b.get(name)}"
        for name in SCORING_FIELDS
        if a.get(name) != b.get(name)
    ]


class AcceptedRun(BaseModel):
    """The last accepted version on one test set, with its per-item scores (no text)."""

    run: str
    variant: str
    dataset: str
    dataset_version: str | None = None
    dataset_sha256: str
    accepted_at: str
    judge_repeats: int
    scoring: dict[str, Any]  # `scoring_basis` of the run's scorecard.json
    consistency: dict[str, float | None] = Field(default_factory=dict)
    rows: list[ItemScores]

    @field_validator("scoring")
    @classmethod
    def _scoring_basis(cls, scoring: dict[str, Any]) -> dict[str, Any]:
        """An entry accepted before a field existed reads it as `scoring_basis` does."""
        return {**scoring, **scoring_basis(scoring)}

    def scored_run(self) -> ScoredRun:
        return ScoredRun(
            label=f"accepted {self.run}:{self.variant}",
            dataset_sha256=self.dataset_sha256,
            rows=self.rows,
            consistency=self.consistency,
        )


class NewFailure(BaseModel):
    """An item that fails a gate the accepted run passed (ids only)."""

    item_id: str
    pair: str
    gates: list[str]


class GateOutcome(BaseModel):
    """What the gate decided and why."""

    passed: bool
    accepted: str
    run: str
    new_failures: list[NewFailure]
    drops: list[RunComparison]  # overall drops beyond noise, per direction
    overall: list[RunComparison]  # the overall comparison per direction


class GateRefusedError(ValueError):
    """The gate cannot judge this run (no accepted run, other items, scored differently)."""


def load_accepted(path: Path = ACCEPTED_RUNS) -> dict[str, AcceptedRun]:
    """The accepted runs by dataset sha256; empty when the file does not exist."""
    if not path.is_file():
        return {}
    raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return {sha: AcceptedRun.model_validate(entry) for sha, entry in raw.items()}


def accept(
    run: ScoredRun,
    *,
    run_name: str,
    variant: str,
    dataset: str,
    dataset_version: str | None,
    judge_repeats: int,
    scoring: dict[str, Any],
    path: Path = ACCEPTED_RUNS,
) -> AcceptedRun:
    """Record ``run`` as the accepted run for its test set, replacing the earlier one."""
    entry = AcceptedRun(
        run=run_name,
        variant=variant,
        dataset=dataset,
        dataset_version=dataset_version,
        dataset_sha256=run.dataset_sha256,
        accepted_at=datetime.now(UTC).isoformat(timespec="seconds"),
        judge_repeats=judge_repeats,
        scoring=scoring,
        consistency=dict(run.consistency),
        rows=run.rows,
    )
    accepted = load_accepted(path)
    accepted[run.dataset_sha256] = entry
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {sha: value.model_dump() for sha, value in sorted(accepted.items())},
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return entry


def new_failures(accepted: AcceptedRun, run: ScoredRun) -> list[NewFailure]:
    """Items failing a gate (or not scored) where the accepted run passed it."""
    before = {row.item_id: row for row in accepted.rows}
    failures = []
    for row in run.rows:
        old = before.get(row.item_id)
        if old is None:
            continue
        if old.scored and not row.scored:
            gates = ["not scored"]
        else:
            gates = sorted(set(row.failed_gates) - set(old.failed_gates))
        if gates:
            failures.append(NewFailure(item_id=row.item_id, pair=row.pair, gates=gates))
    return failures


def check(
    accepted: AcceptedRun,
    run: ScoredRun,
    *,
    scoring: dict[str, Any],
    noise: float = DEFAULT_NOISE_POINTS,
    config: SignificanceConfig | None = None,
) -> GateOutcome:
    """Pass or fail ``run`` against the accepted run (see the module docstring).

    ``scoring`` is the run's `scoring_basis`.
    """
    if differences := scoring_differences(scoring, accepted.scoring):
        raise GateRefusedError(
            "the run was scored differently from the accepted run (this run vs accepted): "
            + "; ".join(differences)
            + ". Rescore one of them the same way so the overall scores compare"
        )
    try:
        comparisons = compare_runs(accepted.scored_run(), run, config, noise)
    except RunMismatchError as exc:
        raise GateRefusedError(str(exc)) from exc
    overall = [c for c in comparisons if c.metric == "overall"]
    drops = [c for c in overall if c.delta is not None and c.delta < -noise]
    failures = new_failures(accepted, run)
    return GateOutcome(
        passed=not failures and not drops,
        accepted=f"{accepted.run}:{accepted.variant}",
        run=run.label,
        new_failures=failures,
        drops=drops,
        overall=overall,
    )


def render_outcome(outcome: GateOutcome, noise: float) -> str:
    """What the gate prints: the verdict, then the failing items and directions by id."""
    lines = [
        f"{'PASS' if outcome.passed else 'FAIL'}: {outcome.run} vs {outcome.accepted}",
    ]
    for c in outcome.overall:
        delta = "–" if c.delta is None else f"{c.delta:+.1f}"
        lines.append(f"- {c.pair}: overall {delta} (noise threshold {noise:g} points)")
    if outcome.new_failures:
        lines.append(f"New critical gate failures ({len(outcome.new_failures)} items):")
        lines += [f"- {f.item_id} ({f.pair}): {', '.join(f.gates)}" for f in outcome.new_failures]
    lines += [
        f"Overall dropped beyond noise in {c.pair}: {c.delta:+.1f}"
        for c in outcome.drops
        if c.delta is not None
    ]
    return "\n".join(lines)
