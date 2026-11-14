"""Eval results pages and `GET /runs` (PAR-102): read-only views of finished runs.

Runs are written with the real `write_run` (offline, `FakeChatModel`) into a
temporary root, so the pages read the same files `parlance eval` writes. One
test reads the committed ablation write-up and checks the page against its
summary.md.
"""

import json
import logging
import re
from collections.abc import Iterator
from html import unescape
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from parlance.api.app import app, get_pipeline, get_review_memory, get_run_store
from parlance.eval.dataset import load_dataset
from parlance.eval.report import render_summary, write_run
from parlance.eval.runner import ItemResult, run_eval
from parlance.eval.runs import RunStore, review_note
from parlance.eval.significance import SignificanceConfig
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, Mode, TranslationRequest, TranslationResult
from parlance.pipeline.modes import LEAVE_ONE_OUT_MODES
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import TranslationPipeline
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from tests.fakes import FakeChatModel

ROOT = Path(__file__).resolve().parents[2]
ABLATION = "results/2026-11-08-ablation-oic-v0.2"
# Fewer resamples than a real run: the pages only read the numbers, they do not test them.
QUICK = SignificanceConfig(bootstrap_resamples=50, permutation_trials=50)


def _manifest(**overrides: Any) -> dict[str, Any]:
    return {
        "started_at": "2026-11-01T10:00:00+00:00",
        "dataset": "tests/fixtures/smoke.jsonl",
        "dataset_sha256": "0" * 64,
        "dataset_version": None,
        "items": 10,
        "origins": ["public"],
        "review_status": {"approved": 10},
        "modes": ["glossary", "full", *(m.value for m in LEAVE_ONE_OUT_MODES)],
        "llm_model": "fake/model",
        "llm_temperature": 0.0,
        "prompt_template": "translate.v1@test",
        "git_sha": "abc1234",
    } | overrides


@pytest.fixture
def results(glossary_terms: list[GlossaryTerm]) -> list[ItemResult]:
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository(glossary_terms + reverse_terms(glossary_terms)),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(ROOT / "src" / "parlance" / "prompts"),
        chat_model=FakeChatModel(),
    )

    def translate(request: TranslationRequest) -> TranslationResult:
        if request.mode is Mode.FULL_MINUS_GLOSSARY and "indemnify" in request.text:
            raise TimeoutError("simulated")
        return pipeline.translate(request)

    items = load_dataset(ROOT / "tests" / "fixtures" / "smoke.jsonl")
    modes = [Mode.GLOSSARY, Mode.FULL, *LEAVE_ONE_OUT_MODES]
    return run_eval(items, modes, translate, glossary_terms)


@pytest.fixture
def roots(tmp_path: Path, results: list[ItemResult]) -> dict[str, Path]:
    runs, committed = tmp_path / "runs", tmp_path / "results"
    write_run(runs / "20261101T100000Z", results, _manifest(), QUICK)
    # A committed write-up of the same run: everything but results.jsonl.
    write_run(committed / "2026-11-01-smoke", results, _manifest(), QUICK)
    (committed / "2026-11-01-smoke" / "results.jsonl").unlink()
    # An older run with pending review, and one on an LLM-reviewed public set.
    pending = _manifest(started_at="2026-10-01T00:00:00+00:00", review_status={"pending": 10})
    write_run(runs / "older" / "20261001T000000Z", results[:20], pending, QUICK)
    llm = _manifest(
        started_at="2026-10-15T00:00:00+00:00", dataset_version="oic-insurance-acts@0.2"
    )
    write_run(runs / "v02", results[:20], llm, QUICK)
    return {"results": committed, "runs": runs}


def _forbid_model_calls() -> TranslationPipeline:
    raise AssertionError("an eval results page must never build a pipeline or call a model")


@pytest.fixture
def client(roots: dict[str, Path]) -> Iterator[TestClient]:
    app.dependency_overrides[get_run_store] = lambda: RunStore(roots)
    app.dependency_overrides[get_pipeline] = _forbid_model_calls
    app.dependency_overrides[get_review_memory] = _forbid_model_calls
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def committed_client() -> Iterator[TestClient]:
    """The real roots: the committed write-ups in docs/results (runs/ is empty in CI)."""
    store = RunStore({"results": ROOT / "docs" / "results", "runs": ROOT / "runs"})
    app.dependency_overrides[get_run_store] = lambda: store
    app.dependency_overrides[get_pipeline] = _forbid_model_calls
    yield TestClient(app)
    app.dependency_overrides.clear()


def _cells(html: str) -> list[str]:
    return [unescape(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", html, flags=re.S)]


def test_run_list_shows_every_run_newest_first(client: TestClient) -> None:
    runs = client.get("/runs").json()
    ids = [r["id"] for r in runs]
    assert set(ids) == {
        "runs/20261101T100000Z",
        "results/2026-11-01-smoke",
        "runs/older/20261001T000000Z",
        "runs/v02",
    }
    assert ids[-1] == "runs/older/20261001T000000Z"
    first = next(r for r in runs if r["id"] == "runs/20261101T100000Z")
    assert first["models"] == ["fake/model"]
    assert "full-minus-memory" in first["modes"]

    html = client.get("/ui/results").text
    for run_id in ids:
        assert f'href="/ui/results/{run_id}"' in html


def test_review_status_is_shown_and_never_claims_a_native_review(client: TestClient) -> None:
    by_id = {r["id"]: r["review"] for r in client.get("/runs").json()}
    assert by_id["runs/older/20261001T000000Z"]["level"] == "pending"
    assert by_id["runs/v02"]["level"] == "llm-reviewed"
    assert "not native-reviewed" in by_id["runs/v02"]["text"]
    # Approved counts alone do not say who reviewed.
    assert by_id["runs/20261101T100000Z"]["level"] == "unknown"
    assert "Reviewer type not recorded" in by_id["runs/20261101T100000Z"]["text"]

    for path in ["/ui/results/runs/v02", "/ui/results/runs/v02/items"]:
        assert "LLM-reviewed, not native-reviewed" in client.get(path).text
    item_id = client.get("/runs/runs/v02/items").json()["rows"][0]["item_id"]
    item_html = client.get(f"/ui/results/runs/v02/items/{item_id}").text
    assert "LLM-reviewed, not native-reviewed" in item_html


def test_run_page_shows_the_summary_md_cells(client: TestClient, roots: dict[str, Path]) -> None:
    html = client.get("/ui/results/runs/20261101T100000Z").text
    summary = (roots["runs"] / "20261101T100000Z" / "summary.md").read_text(encoding="utf-8")
    table_cells = [
        cell.strip()
        for line in summary.splitlines()
        if line.startswith("| en->th") or line.startswith("| th->en")
        for cell in line.strip("|").split("|")
    ]
    assert table_cells
    assert set(table_cells) <= set(_cells(html))
    assert "Feature contribution" in html
    assert "Difference vs glossary" in html
    assert "Token usage" in html


def test_committed_run_borrows_items_from_its_local_twin(client: TestClient) -> None:
    info = next(r for r in client.get("/runs").json() if r["id"] == "results/2026-11-01-smoke")
    assert info["items_run_id"] == "runs/20261101T100000Z"
    page = client.get("/runs/results/2026-11-01-smoke/items").json()
    assert page["items_run_id"] == "runs/20261101T100000Z"
    assert page["total"] == 10


def test_items_page_paginates_and_filters_by_pair(client: TestClient) -> None:
    page = client.get("/runs/runs/20261101T100000Z/items", params={"limit": 3}).json()
    assert page["total"] == 10
    assert len(page["rows"]) == 3
    rest = client.get("/runs/runs/20261101T100000Z/items", params={"offset": 9}).json()
    assert len(rest["rows"]) == 1
    th_en = client.get("/runs/runs/20261101T100000Z/items", params={"pair": "th->en"}).json()
    assert th_en["total"]
    assert all(r["pair"] == "th->en" for r in th_en["rows"])

    html = client.get("/ui/results/runs/20261101T100000Z/items").text
    assert "sentence-level chrF" in html
    assert 'href="/ui/results/runs/20261101T100000Z/items/syn-001"' in html


def test_item_page_shows_source_reference_and_every_mode(
    client: TestClient, results: list[ItemResult]
) -> None:
    item = client.get("/runs/runs/20261101T100000Z/items/syn-001").json()
    expected = [r for r in results if r.item_id == "syn-001"]
    assert [o["mode"] for o in item["outputs"]] == [r.mode for r in expected]
    failed = next(o for o in item["outputs"] if o["mode"] == "full-minus-glossary")
    assert failed["error"]
    assert failed["sentence_chrf"] is None

    html = client.get("/ui/results/runs/20261101T100000Z/items/syn-001").text
    assert f'<div class="segment-text" lang="th">{expected[0].reference}</div>' in html
    assert expected[0].source in unescape(html)
    for r in expected:
        assert f"<h2>{r.mode}</h2>" in html


@pytest.mark.parametrize(
    "path",
    [
        "/ui/results/runs/nope",
        "/ui/results/runs/20261101T100000Z/items/nope",
        "/ui/results/runs/..%2F..%2Fpyproject.toml",
    ],
)
def test_unknown_runs_and_items_are_404_pages(client: TestClient, path: str) -> None:
    response = client.get(path)
    assert response.status_code == 404
    assert "<html" in response.text


def test_committed_run_without_results_and_no_twin_says_so(
    client: TestClient, roots: dict[str, Path]
) -> None:
    manifest_path = roots["results"] / "2026-11-01-smoke" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["started_at"] = "2026-11-02T00:00:00+00:00"  # no local run matches now
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    assert client.get("/runs/results/2026-11-01-smoke/items").status_code == 404
    assert "Not available" in client.get("/ui/results/results/2026-11-01-smoke").text


def test_a_broken_manifest_is_skipped_not_fatal(
    client: TestClient, roots: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    broken = roots["runs"] / "broken"
    broken.mkdir()
    (broken / "manifest.json").write_text("{not json", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        ids = [r["id"] for r in client.get("/runs").json()]
    assert "runs/broken" not in ids
    assert len(ids) == 4
    assert "runs/broken" in caplog.text


def test_results_routes_are_read_only(client: TestClient) -> None:
    """GET only: nothing under /runs or /ui/results can start a run."""
    for route in app.routes:
        path = getattr(route, "path", "")
        if path.startswith(("/runs", "/ui/results")):
            assert getattr(route, "methods", set()) <= {"GET", "HEAD"}, path
    assert client.post("/runs/runs/20261101T100000Z").status_code == 405


def test_committed_ablation_page_matches_its_summary_md(committed_client: TestClient) -> None:
    """PAR-102 acceptance: the PAR-48 ablation run renders with its summary.md numbers."""
    html = committed_client.get(f"/ui/results/{ABLATION}").text
    summary = (ROOT / "docs" / "results" / ABLATION.split("/", 1)[1] / "summary.md").read_text(
        encoding="utf-8"
    )
    cells = _cells(html)
    for line in summary.splitlines():
        if line.startswith(("| en->th", "| th->en")):
            row = [cell.strip() for cell in line.strip().strip("|").split("|")]
            # The row's cells appear consecutively in the page.
            start = next((i for i in range(len(cells)) if cells[i : i + len(row)] == row), None)
            assert start is not None, line
    # Two cells from the feature contribution table, checked by hand against summary.md.
    assert "+3.6 [+3.0, +4.4] *" in cells  # en->th memory, chrF
    assert "+13 [+10, +17] *" in cells  # th->en glossary, term accuracy
    assert "LLM-reviewed, not native-reviewed" in html


def test_a_set_published_unreviewed_is_not_called_native_review_pending() -> None:
    """PAR-73: the Japanese set's items are "pending", but no native review is planned."""
    note = review_note(
        {
            "dataset_version": "jlt-insurance-acts@0.1",
            "items": 668,
            "review_status": {"pending": 668},
            "origins": ["public"],
        }
    )
    assert note.level == "unreviewed"
    assert "native review pending" not in note.text.lower()
    assert "not checked by a native speaker or an LLM" in note.text
    thai_v01 = review_note(
        {
            "dataset_version": "oic-insurance-acts@0.1",
            "items": 2,
            "review_status": {"pending": 2},
            "origins": ["public"],
        }
    )
    assert thai_v01.level == "pending"  # unchanged for a version without an entry


def test_summary_of_an_unreviewed_set_does_not_claim_a_native_review_pending() -> None:
    lines = _summary_review_lines("jlt-insurance-acts@0.1")
    assert lines
    assert "Review: unreviewed." in lines[0]
    assert not any("native review pending" in line.lower() for line in lines)
    assert any("Native review pending" in line for line in _summary_review_lines(None))


def _summary_review_lines(dataset_version: str | None) -> list[str]:
    manifest = {
        "started_at": "2026-11-10T00:00:00+00:00",
        "dataset": "test_set.jsonl",
        "dataset_sha256": "0" * 64,
        "dataset_version": dataset_version,
        "items": 2,
        "origins": ["public"],
        "review_status": {"pending": 2},
        "llm_model": "fake/echo",
        "llm_temperature": 0.0,
        "prompt_template": "translate.v1@x",
        "git_sha": None,
    }
    text = render_summary([], manifest)
    return [line for line in text.splitlines() if line.startswith("> **")]
