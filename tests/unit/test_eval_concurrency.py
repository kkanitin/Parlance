"""Concurrent eval runs (PAR-53): same results in the same order, whatever the concurrency."""

import json
import threading
import time
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parlance import cli
from parlance.config import Settings
from parlance.eval import cli as eval_cli
from parlance.eval.dataset import load_dataset
from parlance.eval.runner import ItemResult, run_eval
from parlance.glossary.importer import reverse_terms
from parlance.models import (
    GlossaryTerm,
    Mode,
    TermReport,
    TranslationRequest,
    TranslationResult,
    Usage,
)
from tests.fakes import FakeChatModel

ROOT = Path(__file__).resolve().parents[2]
SMOKE = ROOT / "tests" / "fixtures" / "smoke.jsonl"
GLOSSARY_CSV = ROOT / "data" / "glossary.csv"
VARIANTS = [Mode.PLAIN, Mode.GLOSSARY]


class FixedTranslator:
    """Answers each request with its text reversed, after a per-source delay.

    Earlier items wait longest, so with several workers they finish after later
    ones. Raises for any source in ``failing``. Records how many calls overlap.
    """

    def __init__(self, delays: dict[str, float], failing: frozenset[str] = frozenset()) -> None:
        self._delays = delays
        self._failing = failing
        self._lock = threading.Lock()
        self._in_flight = 0
        self.max_in_flight = 0
        self.calls: list[tuple[str, str]] = []

    def __call__(self, request: TranslationRequest) -> TranslationResult:
        with self._lock:
            self.calls.append((request.mode.value, request.text))
            self._in_flight += 1
            self.max_in_flight = max(self.max_in_flight, self._in_flight)
        try:
            time.sleep(self._delays.get(request.text, 0.0))
            if request.text in self._failing:
                raise RuntimeError("provider said no")
            return TranslationResult(
                text=request.text[::-1],
                mode=request.mode.value,
                lang_pair=f"{request.source_lang}->{request.target_lang}",
                domain=request.domain,
                register_id=None,
                model="fake/fixed",
                prompt_version=None,
                latency_ms=0,
                usage=Usage(input_tokens=1, output_tokens=1),
                segments=1,
                terms=TermReport(),
            )
        finally:
            with self._lock:
                self._in_flight -= 1


@pytest.fixture
def both_directions(glossary_terms: list[GlossaryTerm]) -> list[GlossaryTerm]:
    return glossary_terms + reverse_terms(glossary_terms)


def _translator(failing: frozenset[str] = frozenset()) -> FixedTranslator:
    items = load_dataset(SMOKE)
    # First item slowest, last item instant: completion order is the reverse of item order.
    delays = {item.source: 0.01 * (len(items) - index) for index, item in enumerate(items)}
    return FixedTranslator(delays, failing)


# Wall-clock time differs between two runs of the same items (PAR-229).
TIMING = {"elapsed_ms": True, "retry_ms": True, "document_context_ms": True}


def _dump(results: list[ItemResult]) -> list[str]:
    return [r.model_dump_json(exclude=TIMING) for r in results]


def test_concurrency_one_calls_in_variant_then_item_order(
    both_directions: list[GlossaryTerm],
) -> None:
    items = load_dataset(SMOKE)
    translator = FixedTranslator({})
    default = run_eval(items, VARIANTS, translator, both_directions)
    explicit = run_eval(items, VARIANTS, translator, both_directions, concurrency=1)

    expected_calls = [(mode.value, item.source) for mode in VARIANTS for item in items]
    assert translator.calls == expected_calls * 2
    assert translator.max_in_flight == 1
    assert _dump(explicit) == _dump(default)


def test_concurrent_results_match_sequential_order_and_content(
    both_directions: list[GlossaryTerm],
) -> None:
    items = load_dataset(SMOKE)
    sequential = run_eval(items, VARIANTS, _translator(), both_directions)

    translator = _translator()
    finished: list[tuple[str, str]] = []
    callers: set[int] = set()

    def on_progress(result: ItemResult) -> None:
        callers.add(threading.get_ident())
        finished.append((result.mode, result.item_id))

    concurrent = run_eval(items, VARIANTS, translator, both_directions, on_progress, concurrency=4)

    assert _dump(concurrent) == _dump(sequential)
    assert translator.max_in_flight == 4
    # Every result is reported once, from the calling thread, in the order calls finished.
    assert sorted(finished) == sorted((r.mode, r.item_id) for r in sequential)
    assert finished != [(r.mode, r.item_id) for r in sequential]
    assert callers == {threading.get_ident()}


def test_concurrent_failures_are_recorded_not_fatal(both_directions: list[GlossaryTerm]) -> None:
    items = load_dataset(SMOKE)
    failing = items[0].source
    results = run_eval(
        items, VARIANTS, _translator(frozenset({failing})), both_directions, concurrency=3
    )

    assert len(results) == len(VARIANTS) * len(items)
    errors = [r for r in results if r.error]
    assert [(r.mode, r.item_id) for r in errors] == [(m.value, items[0].id) for m in VARIANTS]
    assert all(r.error == "RuntimeError: provider said no" for r in errors)
    assert all(r.hypothesis is None for r in errors)
    assert all(r.hypothesis is not None for r in results if r.source != failing)


def test_concurrency_below_one_is_rejected(both_directions: list[GlossaryTerm]) -> None:
    with pytest.raises(ValueError, match="at least 1"):
        run_eval(load_dataset(SMOKE), VARIANTS, FixedTranslator({}), both_directions, concurrency=0)


def _invoke(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *extra: str) -> tuple[int, str]:
    settings = Settings.model_validate({"embedder": "hashing"})
    monkeypatch.setattr(eval_cli, "get_settings", lambda: settings)
    monkeypatch.setattr("parlance.pipeline.factory.LiteLLMChatModel", lambda **_: FakeChatModel())
    args = ["eval", "--set", str(SMOKE), "--modes", "plain,glossary", "--quiet"]
    args += ["--glossary-csv", str(GLOSSARY_CSV), "--out", str(tmp_path), *extra]
    result = CliRunner().invoke(cli.app, args)
    return result.exit_code, result.output


def _outputs(run_dir: Path) -> list[tuple[str, str, str | None]]:
    lines = (run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()
    return [(r["item_id"], r["mode"], r["hypothesis"]) for r in map(json.loads, lines)]


def test_eval_cli_records_concurrency_and_keeps_results(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    code, output = _invoke(tmp_path / "one", monkeypatch)
    assert code == 0, output
    code, output = _invoke(tmp_path / "four", monkeypatch, "--concurrency", "4")
    assert code == 0, output

    [one] = (tmp_path / "one").iterdir()
    [four] = (tmp_path / "four").iterdir()
    assert json.loads((one / "manifest.json").read_text(encoding="utf-8"))["concurrency"] == 1
    manifest = json.loads((four / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["concurrency"] == 4
    assert manifest["rate_limit_retries"] == 0
    assert manifest["rate_limit_backoff"]["max_retries"] > 0
    summary = (four / "summary.md").read_text(encoding="utf-8")
    assert "- Concurrency: 4 model calls at a time; 0 rate-limit retries" in summary
    assert _outputs(four) == _outputs(one)


def test_eval_cli_rejects_zero_concurrency(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, output = _invoke(tmp_path, monkeypatch, "--concurrency", "0")
    assert code == 2
    assert "concurrency" in output
