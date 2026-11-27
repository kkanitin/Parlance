"""Translation scoring end to end (PAR-197): request → `POST /score` → scorecard.

Every shared fixture in `tests/fixtures/scoring/pairs.jsonl` goes through the whole path
(API, alignment, gates, terminology, metric, MQM, aggregation, storage) with a fake
critique.v2 critic and a fake COMET-QE, and its `expect` entry is asserted on the
scorecard that comes back. Offline and torch-free.
"""

import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from parlance.api.app import app, get_scorecard_repository, get_scorer
from parlance.config import PROJECT_ROOT
from parlance.scoring.models import DocumentScorecard
from parlance.scoring.scorer import Scorer
from parlance.scoring.storage import InMemoryScorecardRepository
from tests.scoring_fakes import build_scorer
from tests.scoring_fixtures import pairs_expecting, scoring_pairs

# The test files that assert each `expect` key (the card in tests/fixtures/scoring/README.md).
ASSERTED_BY = {
    "alignment": ["tests/unit/test_scoring_alignment.py", "tests/unit/test_scoring_end_to_end.py"],
    "gates": ["tests/unit/test_scoring_gates.py", "tests/unit/test_scoring_end_to_end.py"],
    "gate_evidence": ["tests/unit/test_scoring_gates.py", "tests/unit/test_scoring_end_to_end.py"],
    "format": ["tests/unit/test_scoring_format_gate.py", "tests/unit/test_scoring_end_to_end.py"],
    "terminology": [
        "tests/unit/test_scoring_terminology.py",
        "tests/unit/test_scoring_end_to_end.py",
    ],
    # Paid and opt-in (-m live_llm): a fake critic would only test the fake.
    "translationese": ["tests/integration/test_scoring_critic_live.py"],
}


@pytest.fixture
def repository() -> InMemoryScorecardRepository:
    return InMemoryScorecardRepository()


@pytest.fixture
def client(
    repository: InMemoryScorecardRepository, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    # Any attempt to import torch or COMET now fails, whatever ran before this test.
    for module in ("torch", "comet"):
        monkeypatch.setitem(sys.modules, module, None)
    app.dependency_overrides[get_scorer] = _fake_scorer
    app.dependency_overrides[get_scorecard_repository] = lambda: repository
    yield TestClient(app)
    app.dependency_overrides.clear()


def _fake_scorer() -> Scorer:
    """A clean scripted critique.v2 critic and fake COMET-QE (no parameters for FastAPI)."""
    return build_scorer()


def _score(client: TestClient, pair: dict[str, Any]) -> DocumentScorecard:
    body: dict[str, Any] = {
        "source_text": pair["source"],
        "translation_text": pair["translation"],
        "source_lang": pair["source_lang"],
        "target_lang": pair["target_lang"],
        "domain": None,
    }
    if "glossary" in pair:
        body["glossary"] = pair["glossary"]
    response = client.post("/score", json=body)
    assert response.status_code == 200, response.text
    return DocumentScorecard.model_validate(response.json()["scorecard"])


def _gate_evidence(card: DocumentScorecard, gate: str) -> list[str]:
    result = next(result for result in card.gates if result.gate == gate)
    return sorted(evidence.kind for evidence in result.evidence)


def _assert_cap(card: DocumentScorecard, gate_fails: bool) -> None:
    """A failed critical gate caps the document at 0; otherwise every layer counts."""
    assert card.capped is gate_fails
    if gate_fails:
        assert card.overall.score == 0.0
    else:
        assert card.overall.score is not None
        assert card.overall.score > 0
    assert card.mqm.score == 100.0  # the fake critic finds nothing
    assert card.metric_name == "comet-qe:fake/comet-qe"
    assert card.metric.score == 80.0


@pytest.mark.parametrize("pair", pairs_expecting("gates"), ids=lambda p: p["id"])
def test_gates_reach_the_scorecard(client: TestClient, pair: dict[str, Any]) -> None:
    card = _score(client, pair)
    expected: dict[str, bool] = pair["expect"]["gates"]
    got: dict[str, bool | None] = {result.gate: result.passed for result in card.gates}
    assert {gate: got[gate] for gate in expected} == expected
    for gate, kinds in pair["expect"].get("gate_evidence", {}).items():
        assert _gate_evidence(card, gate) == sorted(kinds)
    gate_errors = {(e.category, e.subtype) for e in card.errors if e.layer == "gate"}
    for gate, passed in expected.items():
        assert passed or any(category == gate for category, _ in gate_errors)
    _assert_cap(card, gate_fails=not all(expected.values()))


@pytest.mark.parametrize("pair", pairs_expecting("format"), ids=lambda p: p["id"])
def test_the_format_gate_reaches_the_scorecard(client: TestClient, pair: dict[str, Any]) -> None:
    card = _score(client, pair)
    kinds: list[str] = pair["expect"]["format"]
    assert _gate_evidence(card, "format") == sorted(kinds)
    format_gate = card.gate("format")
    assert format_gate is not None
    assert format_gate.passed is (not kinds)
    if kinds:  # other gates may fail too (a changed URL is also a changed number)
        assert card.capped
        assert card.overall.score == 0.0


@pytest.mark.parametrize("pair", pairs_expecting("terminology"), ids=lambda p: p["id"])
def test_terminology_reaches_the_scorecard(client: TestClient, pair: dict[str, Any]) -> None:
    card = _score(client, pair)
    expect = pair["expect"]["terminology"]
    assert card.terminology_adherence.score == expect["adherence"]
    assert card.terminology_consistency.score == expect["consistency"]
    assert card.terminology.score is not None  # an inline glossary always applies
    assert card.overall.score is not None


@pytest.mark.parametrize("pair", pairs_expecting("alignment"), ids=lambda p: p["id"])
def test_alignment_reaches_the_scorecard(client: TestClient, pair: dict[str, Any]) -> None:
    card = _score(client, pair)
    expect = pair["expect"]["alignment"]
    omitted = [i for s in card.segments if not s.target_indices for i in s.source_indices]
    if "omitted_source" in expect:
        assert omitted == expect["omitted_source"]
    if "omitted_count" in expect:
        assert len(omitted) == expect["omitted_count"]
    if "groups" in expect:
        got = [[s.source_indices, s.target_indices] for s in card.segments]
        assert got == expect["groups"]


def test_the_stored_row_matches_the_scorecard(
    client: TestClient, repository: InMemoryScorecardRepository
) -> None:
    pairs = [*pairs_expecting("gates"), *pairs_expecting("terminology")]
    cards = [_score(client, pair) for pair in pairs]
    assert [row["overall"] for row in repository.rows] == [card.overall.score for card in cards]
    stored = repr(repository.rows)
    assert not any(pair["translation"] in stored for pair in pairs)  # scores only


def test_every_expectation_is_asserted() -> None:
    ids = [pair["id"] for pair in scoring_pairs()]
    assert len(ids) == len(set(ids))
    for pair in scoring_pairs():
        assert pair["expect"], pair["id"]
        for key in pair["expect"]:
            assert key in ASSERTED_BY, f"{pair['id']}: no test asserts expect.{key}"
    for key, files in ASSERTED_BY.items():
        reads = (f'pairs_expecting("{key}")', f'["expect"]["{key}"]', f'.get("{key}"')
        for file in files:
            text = (PROJECT_ROOT / Path(file)).read_text(encoding="utf-8")
            assert any(read in text for read in reads), f"{file} does not read expect.{key}"
