"""One answer per identical prompt (`eval --share-answers`, PAR-239)."""

import json
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from itertools import count
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from parlance import cli
from parlance.config import Settings
from parlance.eval import cli as eval_cli
from parlance.eval.experiments import experiment_records
from parlance.eval.runs import RunStore
from parlance.eval.scorecard import load_scorecard
from parlance.eval.scoring_cli import read_manifest
from parlance.eval.speed import SPEED_FILE, TIME_FIELDS, read_speed, run_speed
from parlance.pipeline import factory
from parlance.pipeline.shared_answers import SharedAnswers
from parlance.quality.llm_judge import LLMJudgeEstimator
from parlance.translators.base import ChatCompletion
from tests.eval_runs import GLOSSARY_CSV, SMOKE, eval_run, score
from tests.fakes import FakeChatModel, ScriptedChatModel


def _numbered() -> ScriptedChatModel:
    """A model whose answer to the same prompt is never the same twice."""
    numbers = count(1)
    return ScriptedChatModel(lambda _: f"answer {next(numbers)}")


def test_an_identical_prompt_gets_the_first_answer_and_its_usage() -> None:
    inner = _numbered()
    chat = SharedAnswers(inner)
    first, again = chat.complete("system", "user"), chat.complete("system", "user")
    assert first == again
    assert again.usage.cost_usd == pytest.approx(0.003)
    assert len(inner.prompts) == 1
    assert (chat.calls, chat.shared) == (1, 1)
    assert chat.name == inner.name


def test_a_prompt_that_differs_in_either_message_is_its_own_call() -> None:
    chat = SharedAnswers(_numbered())
    texts = [chat.complete(s, u).text for s, u in (("a", "b"), ("a", "c"), ("d", "b"))]
    assert texts == ["answer 1", "answer 2", "answer 3"]


def test_calls_in_flight_at_once_share_one_answer() -> None:
    inner = _numbered()
    chat = SharedAnswers(inner)
    with ThreadPoolExecutor(8) as pool:
        texts = {f.result().text for f in [pool.submit(chat.complete, "s", "u") for _ in range(32)]}
    assert texts == {"answer 1"}
    assert len(inner.prompts) == 1


def test_a_failed_call_is_asked_again() -> None:
    class FailsOnce:
        name = "fake/fails-once"
        failed = False

        def complete(self, system: str, user: str) -> ChatCompletion:
            if not self.failed:
                self.failed = True
                raise RuntimeError("429")
            return ScriptedChatModel("ok").complete(system, user)

    chat = SharedAnswers(FailsOnce())
    with pytest.raises(RuntimeError):
        chat.complete("s", "u")
    assert chat.complete("s", "u").text == "ok"


@pytest.mark.parametrize("share", [True, False])
def test_the_pipeline_shares_answers_only_when_asked(
    share: bool, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    glossary = tmp_path / "glossary.csv"
    glossary.write_text(
        "term_id,source_lang,target_lang,domain,source_term,target_term,forbidden_variants,notes\n"
        "premium,en,th,insurance,premium,เบี้ยประกันภัย,,\n",
        encoding="utf-8",
    )
    pipeline = factory.build_pipeline(
        Settings(_env_file=None),
        glossary_csv=glossary,
        share_answers=share,
        quality_estimate=True,
    )
    assert isinstance(pipeline.chat_model_for(None), SharedAnswers) is share
    assert isinstance(pipeline._meaning_chat, SharedAnswers) is share
    # Two refine variants on one draft must get one critique, and one score for one text.
    assert pipeline._critic is not None
    assert isinstance(pipeline._critic._chat, SharedAnswers) is share
    assert isinstance(pipeline._quality, LLMJudgeEstimator)
    assert isinstance(pipeline._quality._chat, SharedAnswers) is share


def _latencies(manifest: Mapping[str, Any]) -> set[float | None]:
    return {row["avg_latency_ms"] for row in manifest["summary"]}


def test_a_run_with_shared_answers_shows_no_times(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch, extra=("--share-answers",))
    score(run_dir, monkeypatch)
    manifest = read_manifest(run_dir)

    assert _latencies(manifest) == {None}
    speed = read_speed(run_dir)
    assert speed is not None
    assert speed.share_answers
    for row in speed.rows:
        assert {getattr(row, name) for name in TIME_FIELDS} == {None}
        assert row.model_calls_per_segment is not None
        assert row.cost_usd is not None
    summary = (run_dir / "summary.md").read_text(encoding="utf-8")
    assert "**Shared answers**" in summary
    assert "Milliseconds per segment by stage" not in summary

    records = experiment_records(
        run_dir, manifest, load_scorecard(run_dir), run_speed(run_dir, manifest)
    )
    recorded = [s for r in records for s in r.speed]
    assert recorded
    for s in recorded:
        assert s.segment_ms_p50 is None
        assert s.model_ms_per_segment_p50 is None
        assert s.translation_cost_usd is not None

    result = CliRunner().invoke(
        cli.app, ["eval-compare", str(run_dir), str(run_dir), "--variant", "plain"]
    )
    assert result.exit_code == 0, result.output
    assert "No times for A and B" in result.output


def test_times_stored_by_an_older_shared_run_are_not_shown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Runs written before the times were left out have them in manifest.json and speed.json."""
    run_dir = eval_run(tmp_path, monkeypatch)
    manifest = read_manifest(run_dir)
    assert None not in _latencies(manifest)
    (run_dir / "manifest.json").write_text(
        json.dumps({**manifest, "share_answers": True}), encoding="utf-8"
    )
    stored = json.loads((run_dir / SPEED_FILE).read_text(encoding="utf-8"))
    del stored["share_answers"]
    (run_dir / SPEED_FILE).write_text(json.dumps(stored), encoding="utf-8")
    assert any(row["segment_ms_p50"] is not None for row in stored["rows"])

    speed = run_speed(run_dir, read_manifest(run_dir))
    assert speed is not None
    assert {row.segment_ms_p50 for row in speed.rows} == {None}
    detail = RunStore({"runs": tmp_path}).get_run(f"runs/{run_dir.name}")
    tables = {t.key: t.table for t in detail.tables}
    column = tables["summary"].header.index("Avg latency (ms)")
    assert {row[column] for row in tables["summary"].rows} == {"–"}
    assert "stages" not in tables


def test_a_run_with_its_own_answers_keeps_its_times(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch)
    speed = read_speed(run_dir, read_manifest(run_dir))
    assert speed is not None
    assert not speed.share_answers
    assert all(row.segment_ms_p50 is not None for row in speed.rows)


@pytest.mark.parametrize(
    ("features", "share", "warned"),
    [
        (("glossary,window", "glossary,window,naturalize"), True, True),
        (("glossary,window", "glossary,window,naturalize"), False, False),
        (("glossary,window", "glossary,naturalize"), True, False),  # window shows plain drafts
        (("glossary,window,naturalize",), True, False),  # nothing to share a draft with
    ],
)
def test_sharing_with_a_window_variant_that_changes_its_draft_is_warned_about(
    features: tuple[str, ...],
    share: bool,
    warned: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings.model_validate({"embedder": "hashing"})
    monkeypatch.setattr(eval_cli, "get_settings", lambda: settings)
    monkeypatch.setattr("parlance.pipeline.factory.LiteLLMChatModel", lambda **_: FakeChatModel())
    args = ["eval", "--set", str(SMOKE), "--glossary-csv", str(GLOSSARY_CSV), "--quiet"]
    args += ["--out", str(tmp_path), *(a for f in features for a in ("--features", f))]
    result = CliRunner().invoke(cli.app, [*args, *(["--share-answers"] if share else [])])
    assert result.exit_code == 0, result.output
    assert ("--share-answers cannot give" in result.output) is warned
