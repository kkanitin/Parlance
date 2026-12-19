"""`parlance eval-score` (PAR-201): a stored run scored with the PAR-188 scorecard."""

import json
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parlance import cli
from parlance.config import Settings
from parlance.eval import scoring_cli
from parlance.eval.dataset import load_dataset
from parlance.eval.runner import ItemResult
from parlance.eval.scorecard import (
    SCORING_METHOD_VERSION,
    ItemScores,
    english_words,
    glossary_sha256,
    load_scores,
    scoring_request,
    summarize_scores,
)
from parlance.glossary.importer import read_glossary_csv, reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.scoring.models import DocumentScorecard, ScoringRequest
from parlance.scoring.scorer import Scorer
from tests.eval_runs import GLOSSARY_CSV, SMOKE, eval_run, score
from tests.fakes import ScriptedChatModel
from tests.scoring_fakes import build_scorer


def major_critique(user: str) -> str:
    """One major error on the first segment, its span the translation's first word."""
    first = user.split("TRANSLATION:", 1)[1].split(maxsplit=1)[0]
    count = user.count("TRANSLATION:")
    error = {"span": first, "category": "accuracy", "severity": "major", "explanation": "e"}
    segments = [{"n": n, "errors": [error] if n == 1 else []} for n in range(1, count + 1)]
    return json.dumps({"segments": segments})


def _results(run_dir: Path) -> list[ItemResult]:
    lines = (run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()
    return [ItemResult.model_validate_json(line) for line in lines if line.strip()]


def test_eval_score_writes_a_scorecard_per_item_and_a_summary_per_direction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch)
    record = score(run_dir, monkeypatch)

    scores = load_scores(run_dir)
    results = _results(run_dir)
    assert [(s.item_id, s.variant) for s in scores] == [(r.item_id, r.mode) for r in results]
    assert all(s.scored and s.overall is not None and s.mqm == 100.0 for s in scores)
    assert {s.metric_name for s in scores} == {"comet:fake/comet"}
    summaries = record["summary"]
    assert isinstance(summaries, list)
    assert {(s["pair"], s["variant"]) for s in summaries} == {
        (r.pair, r.mode) for r in results
    }  # both directions, never averaged together
    assert record["judge_repeats"] == 3  # the default: the LLM judge varies between calls
    assert record["weights"] == {"mqm": 0.5, "terminology": 0.3, "metric": 0.2}
    assert record["dataset_sha256"]
    # The scorer's method, so runs scored before a scorer change do not compare silently.
    assert record["scoring_method_version"] == SCORING_METHOD_VERSION == 3


def test_scorecard_files_hold_no_segment_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch)
    score(run_dir, monkeypatch)
    stored = (run_dir / "scorecards.jsonl").read_text(encoding="utf-8")
    stored += (run_dir / "scorecard.json").read_text(encoding="utf-8")
    for result in _results(run_dir):
        for text in (result.source, result.reference, result.hypothesis or ""):
            assert text
            assert text not in stored


def test_the_run_manifest_names_its_glossary_by_content_hash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch)
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["glossary_terms"] > 0
    assert len(manifest["glossary_sha256"]) == 64
    terms = read_glossary_csv(GLOSSARY_CSV)
    assert glossary_sha256(terms) == glossary_sha256(reversed(terms))  # order-free
    assert glossary_sha256(terms) != glossary_sha256(terms[1:])
    record = score(run_dir, monkeypatch)
    assert record["glossary_sha256"] == manifest["glossary_sha256"]


def test_mqm_errors_become_rates_per_500_english_words(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch, modes="plain")
    critic = ScriptedChatModel(major_critique)
    record = score(run_dir, monkeypatch, scorer=lambda: build_scorer(critic_model=critic))
    items = {item.id: item for item in load_dataset(SMOKE)}
    scores = load_scores(run_dir)
    summaries = record["summary"]
    assert isinstance(summaries, list)
    for summary in summaries:
        rows = [s for s in scores if s.pair == summary["pair"]]
        words = sum(english_words(items[s.item_id]) for s in rows)
        assert summary["english_words"] == words
        majors = sum(s.mqm_errors["major"] for s in rows)
        assert majors == len(rows)  # one major error on the first segment of each item
        assert summary["mqm_major_per_500_words"] == pytest.approx(500 * majors / words)
        assert summary["mqm_minor_per_500_words"] == 0


def test_no_critic_scores_without_a_model_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch, modes="plain")
    from parlance.eval import scoring_cli  # noqa: PLC0415

    def no_critic(*_: object, with_critic: bool = True, **__: object) -> object:
        assert with_critic is False
        scorer = build_scorer()
        scorer._critic = None  # the MQM layer off, as with_critic=False does
        return scorer

    monkeypatch.setattr(scoring_cli, "build_scorer", no_critic)
    result = CliRunner().invoke(cli.app, ["eval-score", str(run_dir), "--quiet", "--no-critic"])
    assert result.exit_code == 0, result.output
    scores = load_scores(run_dir)
    assert all(s.mqm is None and s.overall is not None for s in scores)
    record = json.loads((run_dir / "scorecard.json").read_text(encoding="utf-8"))
    assert (record["critic_model"], record["judge_repeats"]) == (None, 0)


def test_a_tracing_configuration_error_scores_untraced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Langfuse keys left in .env for traced evals, while the comet extra (which cannot be
    # installed with langfuse) is synced for scoring: score anyway, with a warning.
    run_dir = eval_run(tmp_path, monkeypatch, modes="plain")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk")  # one key only: a configuration error
    monkeypatch.setattr(scoring_cli, "build_scorer", lambda *_, **__: build_scorer())
    monkeypatch.setattr(
        scoring_cli, "get_settings", lambda: Settings.model_validate({"embedder": "hashing"})
    )

    result = CliRunner().invoke(cli.app, ["eval-score", str(run_dir), "--quiet"])

    assert result.exit_code == 0, result.output
    assert "scoring untraced" in result.output
    assert "LANGFUSE_SECRET_KEY" in result.output
    assert load_scores(run_dir)


def test_a_moved_or_changed_test_set_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch, modes="plain")
    changed = tmp_path / "changed.jsonl"
    changed.write_text(SMOKE.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    result = CliRunner().invoke(cli.app, ["eval-score", str(run_dir), "--set", str(changed)])
    assert result.exit_code == 2
    assert "sha256" in result.output


def test_unscored_items_are_counted_but_not_averaged() -> None:
    rows = [
        ItemScores(
            item_id="a",
            variant="plain",
            pair="en->th",
            doc_id="d",
            source_words=5,
            english_words=5,
            failed_gates=["facts"],
            capped=True,
            overall=0.0,
            mqm=80.0,
            mqm_errors={"minor": 1.0, "major": 0.0, "critical": 0.0},
        ),
        ItemScores(
            item_id="b",
            variant="plain",
            pair="en->th",
            doc_id="d",
            source_words=0,
            english_words=5,
            scored=False,
        ),
    ]
    consistency = [{"variant": "plain", "pair": "en->th", "terms": 4, "one_way": 3}]
    [summary] = summarize_scores(rows, consistency)
    assert (summary.items, summary.scored, summary.l1_failed_items) == (2, 1, 1)
    assert summary.gate_failures["facts"] == 1
    assert summary.overall == 0.0
    assert summary.mqm_minor_per_500_words == pytest.approx(100.0)
    assert summary.terminology_consistency == pytest.approx(75.0)
    assert summary.terminology_adherence is None


def test_scoring_against_another_glossary_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch, modes="plain")
    edited = tmp_path / "glossary.csv"
    lines = GLOSSARY_CSV.read_text(encoding="utf-8").splitlines(keepends=True)
    edited.write_text("".join(lines[:-1]), encoding="utf-8")  # one term fewer
    monkeypatch.setattr(scoring_cli, "build_scorer", lambda *_, **__: build_scorer())
    result = CliRunner().invoke(
        cli.app, ["eval-score", str(run_dir), "--quiet", "--glossary-csv", str(edited)]
    )
    assert result.exit_code == 2, result.output
    assert "not the one the run used" in result.output
    assert not (run_dir / "scorecard.json").exists()


def test_a_limited_run_is_checked_against_the_terms_of_its_own_items(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch, modes="plain", extra=("--limit", "2"))
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    record = score(run_dir, monkeypatch)
    assert record["glossary_sha256"] == manifest["glossary_sha256"]


class ScoringError(RuntimeError):
    status_code = 500


def _failing_scorer(fails: Callable[[str, int], bool]) -> Callable[[], Scorer]:
    """A fake scorer whose ``n``-th call for a source raises when ``fails(source, n)``."""
    calls: Counter[str] = Counter()

    def build() -> Scorer:
        scorer = build_scorer()
        real = scorer.score

        def score_or_fail(request: ScoringRequest) -> DocumentScorecard:
            calls[request.source_text] += 1
            if fails(request.source_text, calls[request.source_text]):
                raise ScoringError(f"critic echoed: {request.translation_text}")
            return real(request)

        scorer.score = score_or_fail  # type: ignore[method-assign]
        return scorer

    return build


def test_a_failing_item_is_written_unscored_and_the_rest_of_the_run_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch, modes="plain")
    [first, second, *_] = _results(run_dir)
    record = score(
        run_dir,
        monkeypatch,
        scorer=_failing_scorer(
            lambda source, n: source == first.source or (source == second.source and n == 1)
        ),
    )
    by_item = {row.item_id: row for row in load_scores(run_dir)}
    failed = by_item[first.item_id]
    assert not failed.scored
    assert failed.reason == "scoring failed: ScoringError (HTTP 500)"  # never the message
    assert failed.failed_repeats == 3
    partial = by_item[second.item_id]
    assert partial.scored
    assert (partial.repeats, partial.failed_repeats) == (2, 1)
    assert sum(row.scored for row in by_item.values()) == len(by_item) - 1
    assert record["scoring_failures"] == {"items": 1, "repeats": 4}
    stored = (run_dir / "scorecards.jsonl").read_text(encoding="utf-8")
    assert "critic echoed" not in stored


def test_eval_score_warns_about_failed_items(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch, modes="plain")
    first = _results(run_dir)[0]
    builder = _failing_scorer(lambda source, _: source == first.source)
    monkeypatch.setattr(scoring_cli, "build_scorer", lambda *_, **__: builder())
    result = CliRunner().invoke(cli.app, ["eval-score", str(run_dir), "--quiet"])
    assert result.exit_code == 0, result.output
    assert "1 items could not be scored" in result.output


def test_eval_score_writes_nothing_when_every_item_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch, modes="plain")
    builder = _failing_scorer(lambda *_: True)
    monkeypatch.setattr(scoring_cli, "build_scorer", lambda *_, **__: builder())
    result = CliRunner().invoke(cli.app, ["eval-score", str(run_dir), "--quiet"])
    assert result.exit_code == 1
    assert "every item" in result.output
    assert not (run_dir / "scorecard.json").exists()


def test_l2_adherence_is_scored_on_the_item_labels(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # PAR-225: the scorer counts each item's expected_terms, as eval's term accuracy does.
    run_dir = eval_run(tmp_path, monkeypatch, modes="glossary")
    terms = read_glossary_csv(GLOSSARY_CSV)
    glossary = InMemoryGlossaryRepository(terms + reverse_terms(terms))
    score(run_dir, monkeypatch, lambda: build_scorer(glossary=glossary), ("--no-critic",))
    scores = {(s.item_id, s.variant): s.terminology for s in load_scores(run_dir)}
    results = _results(run_dir)
    assert any(r.expected_terms.accuracy is not None for r in results)
    for result in results:
        accuracy = result.expected_terms.accuracy
        expected = None if accuracy is None else pytest.approx(100.0 * accuracy)
        assert scores[(result.item_id, result.mode)] == expected, result.item_id


def test_the_scoring_request_carries_the_labels_as_they_are() -> None:
    [item, *_] = load_dataset(SMOKE)
    result = ItemResult.model_validate(
        {"item_id": item.id, "mode": "plain", "features": [], "pair": item.pair_label,
         "doc_id": item.doc_id, "origin": item.origin, "source": item.source,
         "reference": item.reference, "hypothesis": "x", "expected_terms": {}, "result": None}
    )  # fmt: skip
    assert scoring_request(result, item).expected_terms == item.expected_terms
    unlabelled = item.model_copy(update={"expected_terms": []})
    assert scoring_request(result, unlabelled).expected_terms == []  # not None: no term
