"""The scorecard tables hold no customer text (PAR-189).

The scorecard response carries spans, explanations and evidence text; the database must
not. These tests pin the columns, refuse any `Text` column (or a long `String`, where text
could hide) and check that the rows built from a scorecard carry none of its text.
"""

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text

from parlance.db import scorecard, scorecard_error
from parlance.scoring.storage import InMemoryScorecardRepository, error_rows, scorecard_row
from tests.scoring_samples import SECRET_EXPLANATION, SECRET_SPAN, sample_scorecard

MAX_NAME_LENGTH = 128  # model names; anything longer could hold a sentence

SCORECARD_COLUMNS = {
    "id", "created_at", "source_lang", "target_lang", "domain", "has_reference",
    "segment_count", "source_words", "overall", "capped", "mqm", "terminology",
    "terminology_adherence", "terminology_consistency", "metric", "metric_name", "chrf",
    "comet", "comet_model", "gate_facts", "gate_negation", "gate_identifiers",
    "gate_omission", "gate_format", "translationese_count", "dropped_annotations",
    "critic_model", "critique_template", "weight_mqm", "weight_terminology",
    "weight_metric", "critical_cap", "input_tokens", "output_tokens", "cost_usd",
}  # fmt: skip
ERROR_COLUMNS = {"id", "scorecard_id", "segment_index", "layer", "category", "subtype",
                 "severity"}  # fmt: skip


def test_columns_are_pinned() -> None:
    assert set(scorecard.c.keys()) == SCORECARD_COLUMNS
    assert set(scorecard_error.c.keys()) == ERROR_COLUMNS


def test_no_text_column() -> None:
    for table in (scorecard, scorecard_error):
        for column in table.columns:
            assert not isinstance(column.type, Text), f"{table.name}.{column.name} is Text"
            assert isinstance(column.type, Integer | Float | Boolean | DateTime | String), (
                f"{table.name}.{column.name}: {column.type!r}"
            )
            if isinstance(column.type, String):
                length = column.type.length
                assert length is not None, f"{table.name}.{column.name} has no length"
                assert length <= MAX_NAME_LENGTH, (
                    f"{table.name}.{column.name} is String({length}): text could hide there"
                )


def test_rows_fill_every_column_but_the_generated_ones() -> None:
    card = sample_scorecard()
    assert set(scorecard_row(card)) == SCORECARD_COLUMNS - {"id", "created_at"}
    for row in error_rows(card):
        assert set(row) == ERROR_COLUMNS - {"id", "scorecard_id"}


def test_stored_rows_carry_no_customer_text() -> None:
    repository = InMemoryScorecardRepository()
    card = sample_scorecard()
    first = repository.save(card)
    assert repository.save(card) == first + 1
    stored = repr(repository.rows) + repr(repository.errors)
    for fragment in (SECRET_SPAN, "POL-2026-0042", SECRET_EXPLANATION, *card.warnings):
        assert fragment not in stored
    assert [row["category"] for row in repository.errors[:2]] == ["facts", "fluency"]
    assert repository.rows[0]["gate_facts"] is False
    assert repository.rows[0]["gate_format"] is None  # did not run
    assert repository.rows[0]["terminology_consistency"] is None
