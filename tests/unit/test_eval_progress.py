"""Eval progress lines (PAR-95): position, errors so far and an estimated finish time."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parlance import cli
from parlance.config import Settings
from parlance.eval import cli as eval_cli
from parlance.eval.progress import ProgressReporter
from parlance.eval.runner import ItemResult
from parlance.models import TermReport
from tests.fakes import FakeChatModel

ROOT = Path(__file__).resolve().parents[2]
SMOKE = ROOT / "tests" / "fixtures" / "smoke.jsonl"
GLOSSARY_CSV = ROOT / "data" / "glossary.csv"
START = datetime(2026, 11, 8, 10, 0, 0, tzinfo=UTC)


def _result(item_id: str, error: str | None = None) -> ItemResult:
    return ItemResult(
        item_id=item_id,
        mode="full@ollama_chat/qwen3:8b",
        features=["glossary", "memory"],
        pair="en->th",
        doc_id="doc",
        origin="public",
        source="s",
        reference="r",
        hypothesis=None if error else "h",
        expected_terms=TermReport(hit=["ins-001"], missed=[] if error is None else ["ins-002"]),
        result=None,
        error=error,
    )


class _Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now


def test_line_shows_position_errors_and_finish_time() -> None:
    clock = _Clock()
    reporter = ProgressReporter(total=4, clock=clock)

    clock.now = START + timedelta(seconds=10)
    first = reporter.line(_result("life-act-s18"))
    clock.now = START + timedelta(seconds=20)
    second = reporter.line(_result("life-act-s19", error="Timeout: slow"))

    assert first.startswith("[1/4  25%]")
    assert "full@ollama_chat/qwen3:8b" in first
    assert "life-act-s18" in first
    assert "1/1 terms" in first
    assert "errors 0" in first
    # 10 s per item so far, 3 left: finishes 30 s after the first item, at 10:00:40 UTC.
    assert reporter.finish_estimate() is not None

    assert second.startswith("[2/4  50%]")
    assert "ERR" in second
    assert "errors 1" in second
    # 2 items in 20 s, 2 left: 20 s more.
    assert reporter.finish_estimate() == START + timedelta(seconds=40)


def test_finish_time_is_local_clock_time() -> None:
    clock = _Clock()
    reporter = ProgressReporter(total=2, clock=clock)
    clock.now = START + timedelta(seconds=30)
    line = reporter.line(_result("a"))
    expected = (START + timedelta(seconds=60)).astimezone().strftime("%H:%M")
    assert f"ETA {expected}" in line


def test_last_item_has_no_estimate() -> None:
    clock = _Clock()
    reporter = ProgressReporter(total=1, clock=clock)
    clock.now = START + timedelta(seconds=5)
    line = reporter.line(_result("a"))
    assert line.startswith("[1/1 100%]")
    assert "ETA" not in line


def _run_eval(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *extra: str) -> tuple[str, Path]:
    settings = Settings.model_validate({"embedder": "hashing"})
    monkeypatch.setattr(eval_cli, "get_settings", lambda: settings)
    monkeypatch.setattr("parlance.pipeline.factory.LiteLLMChatModel", lambda **_: FakeChatModel())
    args = ["eval", "--set", str(SMOKE), "--modes", "plain,glossary"]
    args += ["--glossary-csv", str(GLOSSARY_CSV), "--out", str(tmp_path), "--limit", "2", *extra]
    result = CliRunner().invoke(cli.app, args)
    assert result.exit_code == 0, result.output
    [run_dir] = tmp_path.iterdir()
    return result.stderr, run_dir


def test_eval_reports_progress_without_changing_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stderr, run_dir = _run_eval(tmp_path / "loud", monkeypatch)
    assert "[1/4  25%]" in stderr
    assert "[4/4 100%]" in stderr

    quiet_stderr, quiet_dir = _run_eval(tmp_path / "quiet", monkeypatch, "--quiet")
    assert "[1/4" not in quiet_stderr

    def outputs(directory: Path) -> list[tuple[str, str, str | None]]:
        lines = (directory / "results.jsonl").read_text(encoding="utf-8").splitlines()
        return [(r["item_id"], r["mode"], r["hypothesis"]) for r in map(json.loads, lines)]

    assert outputs(run_dir) == outputs(quiet_dir)
