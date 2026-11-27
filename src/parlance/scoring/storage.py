"""Where scorecards are kept (PAR-189): scores, gate results and error metadata only.

`scorecard_row` and `error_rows` are the one place a `DocumentScorecard` becomes stored
values. They copy numbers, flags and fixed names (gate names, MQM categories, model
names), never a span, explanation, evidence text or segment text.
"""

import threading
from typing import Any, Protocol

from sqlalchemy import Engine, insert

from parlance.db import scorecard, scorecard_error
from parlance.scoring.models import DocumentScorecard


class ScorecardRepository(Protocol):
    """Saves a scorecard's stored fields and returns its id."""

    def save(self, card: DocumentScorecard) -> int: ...


def scorecard_row(card: DocumentScorecard) -> dict[str, Any]:
    """The `scorecard` row of ``card``: no customer text."""
    gates = {f"gate_{gate.gate}": gate.passed for gate in card.gates}
    return {
        "source_lang": card.source_lang,
        "target_lang": card.target_lang,
        "domain": card.domain,
        "has_reference": card.has_reference,
        "segment_count": len(card.segments),
        "source_words": card.source_words,
        "overall": card.overall.score,
        "capped": card.capped,
        "mqm": card.mqm.score,
        "terminology": card.terminology.score,
        "terminology_adherence": card.terminology_adherence.score,
        "terminology_consistency": card.terminology_consistency.score,
        "metric": card.metric.score,
        "metric_name": card.metric_name,
        "chrf": card.chrf.score,
        "comet": card.comet.score,
        "comet_model": card.comet_model,
        "gate_facts": gates.get("gate_facts"),
        "gate_negation": gates.get("gate_negation"),
        "gate_identifiers": gates.get("gate_identifiers"),
        "gate_omission": gates.get("gate_omission"),
        "gate_format": gates.get("gate_format"),
        "translationese_count": card.translationese_count,
        "dropped_annotations": card.dropped_annotations,
        "critic_model": card.critic_model,
        "critique_template": card.critique_template,
        "weight_mqm": card.weights["mqm"],
        "weight_terminology": card.weights["terminology"],
        "weight_metric": card.weights["metric"],
        "critical_cap": card.critical_cap,
        "input_tokens": card.usage.input_tokens,
        "output_tokens": card.usage.output_tokens,
        "cost_usd": card.usage.cost_usd,
    }


def error_rows(card: DocumentScorecard) -> list[dict[str, Any]]:
    """The `scorecard_error` rows of ``card`` (without `scorecard_id`): metadata only."""
    return [
        {
            "segment_index": error.segment_index,
            "layer": error.layer,
            "category": error.category,
            "subtype": error.subtype,
            "severity": error.severity,
        }
        for error in card.errors
    ]


class InMemoryScorecardRepository:
    """Keeps stored rows in a list (tests, and a server without a database)."""

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []
        self.errors: list[dict[str, Any]] = []
        self._lock = threading.Lock()  # the API saves from worker threads

    def save(self, card: DocumentScorecard) -> int:
        with self._lock:
            scorecard_id = len(self.rows) + 1
            self.rows.append({"id": scorecard_id, **scorecard_row(card)})
            self.errors.extend({"scorecard_id": scorecard_id, **row} for row in error_rows(card))
            return scorecard_id


class PostgresScorecardRepository:
    """Writes the scorecard and its errors in one transaction."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def save(self, card: DocumentScorecard) -> int:
        with self._engine.begin() as conn:
            scorecard_id = int(
                conn.execute(
                    insert(scorecard).values(**scorecard_row(card)).returning(scorecard.c.id)
                ).scalar_one()
            )
            rows = [{"scorecard_id": scorecard_id, **row} for row in error_rows(card)]
            if rows:
                conn.execute(insert(scorecard_error), rows)
        return scorecard_id
