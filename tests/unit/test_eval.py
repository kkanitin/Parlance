import json
from pathlib import Path

import pytest

from parlance.eval.dataset import DatasetError, label_problems, load_dataset
from parlance.eval.metrics import chrf, term_accuracy
from parlance.eval.report import summarize, write_run
from parlance.eval.runner import run_eval
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, Mode, TermReport, TranslationRequest, TranslationResult
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import TranslationPipeline
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from tests.fakes import FakeChatModel

ROOT = Path(__file__).resolve().parents[2]
SMOKE = ROOT / "tests" / "fixtures" / "smoke.jsonl"


@pytest.fixture
def both_directions(glossary_terms: list[GlossaryTerm]) -> list[GlossaryTerm]:
    return glossary_terms + reverse_terms(glossary_terms)


def test_smoke_set_loads_and_is_all_synthetic() -> None:
    items = load_dataset(SMOKE)
    assert len(items) == 10
    assert {i.origin for i in items} == {"synthetic"}
    assert {i.pair_label for i in items} == {"en->th", "th->en"}


def test_smoke_labels_match_glossary_and_sources(both_directions: list[GlossaryTerm]) -> None:
    # Every labelled expected term exists and is detectable in its source sentence.
    assert label_problems(load_dataset(SMOKE), both_directions) == []


def test_label_problems_are_reported(tmp_path: Path, both_directions: list[GlossaryTerm]) -> None:
    line = json.loads(SMOKE.read_text(encoding="utf-8").splitlines()[0])
    line["expected_terms"] = ["ins-005", "nope"]  # premium is not in syn-001's source
    path = tmp_path / "set.jsonl"
    path.write_text(json.dumps(line, ensure_ascii=False), encoding="utf-8")
    problems = label_problems(load_dataset(path), both_directions)
    assert problems == [
        "syn-001: unknown term ids ['nope']",
        "syn-001: expected terms not found in source ['ins-005']",
    ]


def test_invalid_register_rejected(tmp_path: Path) -> None:
    line = json.loads(SMOKE.read_text(encoding="utf-8").splitlines()[0])
    line["register"] = "pirate"
    path = tmp_path / "set.jsonl"
    path.write_text(json.dumps(line, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(DatasetError, match=":1:"):
        load_dataset(path)


def test_chrf_bounds() -> None:
    assert chrf(["ผู้เอาประกันภัย"], ["ผู้เอาประกันภัย"]) == pytest.approx(100.0)
    assert chrf(["abc"], ["xyz"]) < 10


def test_term_accuracy_is_micro_averaged() -> None:
    reports = [TermReport(hit=["a", "b"], missed=[]), TermReport(hit=[], missed=["c", "d"])]
    assert term_accuracy(reports) == 0.5
    assert term_accuracy([TermReport()]) is None


def test_end_to_end_eval_writes_run(tmp_path: Path, both_directions: list[GlossaryTerm]) -> None:
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository(both_directions),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(ROOT / "src" / "parlance" / "prompts"),
        chat_model=FakeChatModel(),
    )
    calls = 0

    def translate(request: TranslationRequest) -> TranslationResult:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise TimeoutError("simulated")
        return pipeline.translate(request)

    items = load_dataset(SMOKE)
    results = run_eval(items, [Mode.PLAIN, Mode.GLOSSARY], translate, both_directions)
    assert len(results) == 20
    assert results[0].error == "TimeoutError: simulated"

    manifest = {
        "started_at": "2026-11-06T00:00:00+00:00",
        "dataset": "smoke.jsonl",
        "dataset_sha256": "0" * 64,
        "items": 10,
        "origins": ["synthetic"],
        "llm_model": "fake/echo",
        "llm_temperature": 0.0,
        "prompt_template": "translate.v1@x",
        "git_sha": "abc",
    }
    rows = write_run(tmp_path / "run", results, manifest)
    assert [(r.pair, r.mode, r.n) for r in rows] == [
        ("en->th", "glossary", 7),
        ("en->th", "plain", 7),
        ("th->en", "glossary", 3),
        ("th->en", "plain", 3),
    ]
    plain_en_th = rows[1]
    assert plain_en_th.errors == 1
    summary = (tmp_path / "run" / "summary.md").read_text(encoding="utf-8")
    assert "Synthetic smoke set" in summary
    assert "| en->th | plain | 7 |" in summary
    lines = (tmp_path / "run" / "results.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 20
    saved = json.loads((tmp_path / "run" / "manifest.json").read_text(encoding="utf-8"))
    assert saved["summary"][0]["mode"] == "glossary"


def test_summary_handles_all_errors() -> None:
    from parlance.eval.runner import ItemResult  # noqa: PLC0415

    failed = ItemResult(
        item_id="x",
        mode=Mode.PLAIN,
        pair="en->th",
        doc_id="d",
        origin="synthetic",
        source="s",
        reference="r",
        hypothesis=None,
        expected_terms=TermReport(missed=["t"]),
        result=None,
        error="boom",
    )
    [row] = summarize([failed])
    assert row.chrf is None
    assert row.errors == 1
    assert row.term_accuracy is None


def test_summary_flags_pending_native_review_and_dataset_version() -> None:
    from parlance.eval.report import render_summary  # noqa: PLC0415

    manifest = {
        "started_at": "2026-11-07T00:00:00+00:00",
        "dataset": "data/public/v0.1/test_set.jsonl",
        "dataset_sha256": "1" * 64,
        "dataset_version": "oic-insurance-acts@0.1",
        "items": 640,
        "review_status": {"pending": 600, "approved": 40},
        "origins": ["public"],
        "llm_model": "fake/echo",
        "llm_temperature": 0.0,
        "prompt_template": "translate.v1@x",
        "git_sha": "abc",
    }
    summary = render_summary([], manifest)
    assert "version `oic-insurance-acts@0.1`" in summary
    assert "Native review pending for 600 of 640 items" in summary
    assert "Synthetic smoke set" not in summary
    reviewed = render_summary([], {**manifest, "review_status": {"approved": 640}})
    assert "Native review pending" not in reviewed
