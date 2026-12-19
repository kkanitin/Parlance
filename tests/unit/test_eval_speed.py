"""Speed per run (PAR-229): item, segment, document and stage times, calls and cost."""

import json
import threading
import time
from pathlib import Path

import pytest
from litellm.exceptions import RateLimitError
from typer.testing import CliRunner

from parlance import cli
from parlance.config import Settings
from parlance.eval import cli as eval_cli
from parlance.eval.dataset import load_dataset
from parlance.eval.runner import ItemResult, RateLimitBackoff, run_eval
from parlance.eval.speed import (
    SPEED_FILE,
    SpeedReport,
    percentile,
    read_speed,
    speed_row,
    speed_rows,
    speed_table,
    stage_table,
)
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, Mode, TermReport, Timings, TranslationResult, Usage
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import TranslationPipeline
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from parlance.translators.base import ChatCompletion
from tests.fakes import FakeChatModel

ROOT = Path(__file__).resolve().parents[2]
SMOKE = ROOT / "tests" / "fixtures" / "smoke.jsonl"
GLOSSARY_CSV = ROOT / "data" / "glossary.csv"
SLOW_SECONDS = 0.03


class SlowChatModel(FakeChatModel):
    """Takes ``SLOW_SECONDS`` per call; raises a rate limit for the first ``failures``."""

    def __init__(self, failures: int = 0) -> None:
        super().__init__()
        self._failures = failures
        self._lock = threading.Lock()

    def complete(self, system: str, user: str) -> ChatCompletion:
        time.sleep(SLOW_SECONDS)
        with self._lock:
            fail = self._failures > 0
            self._failures -= fail
        if fail:
            raise RateLimitError(message="slow down", llm_provider="anthropic", model=self.name)
        return super().complete(system, user)


def _pipeline(chat: FakeChatModel, terms: list[GlossaryTerm]) -> TranslationPipeline:
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository(terms + reverse_terms(terms)),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(ROOT / "src" / "parlance" / "prompts"),
        chat_model=chat,
    )


def _run(glossary_terms: list[GlossaryTerm], chat: SlowChatModel) -> list[ItemResult]:
    items = load_dataset(SMOKE)[:4]
    return run_eval(
        items,
        [Mode.GLOSSARY],
        _pipeline(chat, glossary_terms).translate,
        glossary_terms,
        backoff=RateLimitBackoff(max_retries=5, base_seconds=0.0),
        sleep=lambda _seconds: None,
    )


def test_each_item_records_its_time_and_the_stages_add_up(
    glossary_terms: list[GlossaryTerm],
) -> None:
    results = _run(glossary_terms, SlowChatModel())

    for r in results:
        assert r.result is not None
        assert r.result.timings is not None
        assert r.elapsed_ms is not None
        assert r.elapsed_ms >= r.result.timings.total_ms >= SLOW_SECONDS * 1000
        stages = sum(r.result.timings.stages_ms.values()) + r.document_context_ms
        assert stages >= 0.95 * r.elapsed_ms  # what no stage covers is small
        assert r.retry_ms == 0.0


def test_rate_limited_attempts_count_as_retry_time_not_item_time(
    glossary_terms: list[GlossaryTerm],
) -> None:
    results = _run(glossary_terms, SlowChatModel(failures=2))

    [retried] = [r for r in results if r.rate_limit_retries]
    assert retried.rate_limit_retries == 2
    assert retried.retry_ms >= 2 * SLOW_SECONDS * 1000
    assert retried.elapsed_ms is not None
    assert retried.result is not None
    assert retried.result.timings is not None
    # Item time is the successful attempt only: the two failed ones (>= 2 slow calls) are
    # not in it, so it is close to that attempt's own translation time.
    assert retried.elapsed_ms - retried.result.timings.total_ms < SLOW_SECONDS * 1000
    [row] = speed_rows(results)
    assert row.rate_limit_retries == 2
    assert row.retry_ms == pytest.approx(retried.retry_ms)


def test_a_speed_row_has_every_number(glossary_terms: list[GlossaryTerm]) -> None:
    results = _run(glossary_terms, SlowChatModel())

    [row] = speed_rows(results)

    segments = sum(r.result.segments for r in results if r.result)
    assert (row.items, row.translated, row.timed, row.segments) == (4, 4, 4, segments)
    for value in (
        row.item_ms_p50,
        row.item_ms_p95,
        row.segment_ms_p50,
        row.segment_ms_p95,
        row.model_ms_per_segment_p50,
        row.document_ms_mean,
    ):
        assert value is not None
        assert value > 0
    assert row.item_ms_p50 is not None
    assert row.item_ms_p95 is not None
    assert row.item_ms_p95 >= row.item_ms_p50 >= SLOW_SECONDS * 1000
    assert row.model_calls_per_segment == pytest.approx(len(results) / segments)
    assert row.stage_ms_per_segment is not None
    assert list(row.stage_ms_per_segment) == ["retrieve", "translate", "check"]
    # FakeChatModel: 10 tokens in, 5 out, USD 0.001 per call.
    assert row.input_tokens_per_segment == pytest.approx(10 * len(results) / segments)
    assert row.cost_usd == pytest.approx(0.001 * len(results))
    assert row.cost_usd_per_1k_segments == pytest.approx(1000 * 0.001 * len(results) / segments)


def _old_result(item_id: str, doc_id: str, *, error: bool = False) -> ItemResult:
    """A result as runs before PAR-229 wrote it: model time and usage, no timings."""
    result = TranslationResult(
        text="x",
        mode="glossary",
        lang_pair="en→th",
        domain="insurance",
        register_id="formal",
        model="fake/echo",
        prompt_version="translate.v1",
        latency_ms=200,
        usage=Usage(input_tokens=100, output_tokens=40, cost_usd=0.01),
        segments=2,
        terms=TermReport(),
    )
    return ItemResult(
        item_id=item_id,
        mode="glossary",
        pair="en→th",
        doc_id=doc_id,
        origin="synthetic",
        source="s",
        reference="r",
        hypothesis=None if error else "x",
        expected_terms=TermReport(),
        result=None if error else result,
        error="ModelCallError: boom" if error else None,
    )


def test_a_run_before_par_229_has_model_time_and_cost_but_no_item_time() -> None:
    results = [_old_result("a", "d1"), _old_result("b", "d1"), _old_result("c", "d2", error=True)]

    row = speed_row("glossary", "en→th", results)

    assert (row.items, row.translated, row.timed, row.segments) == (3, 2, 0, 4)
    assert row.model_ms_per_segment_p50 == 100.0
    assert row.cost_usd_per_segment == pytest.approx(0.005)
    assert row.item_ms_p50 is None
    assert row.stage_ms_per_segment is None
    assert row.model_calls_per_segment is None
    assert row.documents == 0
    table = speed_table([row])
    assert table is not None
    assert table.rows[0][2] == "– / –"
    assert stage_table([row]) is None


def test_document_time_sums_items_and_skips_a_document_with_a_failed_item() -> None:
    done = [
        _old_result("a", "d1").model_copy(update={"elapsed_ms": 100.0}),
        _old_result("b", "d1").model_copy(update={"elapsed_ms": 300.0}),
        _old_result("c", "d2").model_copy(update={"elapsed_ms": 50.0}),
        _old_result("d", "d2", error=True).model_copy(update={"elapsed_ms": 10.0}),
    ]
    for r in done:
        if r.result is not None:
            r.result.timings = Timings(total_ms=1.0, stages_ms={"translate": 1.0}, model_calls=1)

    row = speed_row("glossary", "en→th", done)

    assert row.documents == 1
    assert row.document_ms_mean == 400.0


def test_percentile_interpolates_and_is_none_without_values() -> None:
    assert percentile([], 50) is None
    assert percentile([10.0], 95) == 10.0
    assert percentile([0.0, 100.0], 95) == 95.0


def _run_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    settings = Settings.model_validate({"embedder": "hashing"})
    monkeypatch.setattr(eval_cli, "get_settings", lambda: settings)
    monkeypatch.setattr("parlance.pipeline.factory.LiteLLMChatModel", lambda **_: FakeChatModel())
    args = ["eval", "--set", str(SMOKE), "--modes", "plain,glossary", "--limit", "3"]
    args += ["--glossary-csv", str(GLOSSARY_CSV), "--out", str(tmp_path)]
    result = CliRunner().invoke(cli.app, args)
    assert result.exit_code == 0, result.output
    [run_dir] = tmp_path.iterdir()
    return run_dir


def test_eval_writes_speed_json_without_text_and_a_speed_section(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = _run_cli(tmp_path, monkeypatch)

    speed = read_speed(run_dir)
    assert speed is not None
    assert speed.concurrency == 1
    assert speed.machine is not None
    assert speed.machine["cpu_count"]
    assert {r.variant for r in speed.rows} == {"plain", "glossary"}
    raw = (run_dir / SPEED_FILE).read_text(encoding="utf-8")
    for line in (run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines():
        item = json.loads(line)
        for text in (item["source"], item["reference"], item["hypothesis"]):
            assert text not in raw
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["machine"] == speed.machine
    summary = (run_dir / "summary.md").read_text(encoding="utf-8")
    assert "## Speed" in summary
    assert "Milliseconds per segment by stage" in summary


def test_eval_speed_rebuilds_speed_json_from_results(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = _run_cli(tmp_path, monkeypatch)
    written = read_speed(run_dir)
    (run_dir / SPEED_FILE).unlink()

    result = CliRunner().invoke(cli.app, ["eval-speed", str(run_dir)])

    assert result.exit_code == 0, result.output
    assert read_speed(run_dir) == written


def test_eval_speed_needs_results(tmp_path: Path) -> None:
    result = CliRunner().invoke(cli.app, ["eval-speed", str(tmp_path)])

    assert result.exit_code == 1
    assert "no results.jsonl" in result.output


def test_a_run_without_speed_json_reads_as_none(tmp_path: Path) -> None:
    assert read_speed(tmp_path) is None
    assert SpeedReport(rows=[]).version == 1
