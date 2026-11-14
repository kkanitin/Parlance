"""A model as part of a variant: `full@<model>` labels, wiring, and cross-model reports."""

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from parlance import cli
from parlance.api import app as api
from parlance.config import Settings
from parlance.eval import cli as eval_cli
from parlance.eval.dataset import load_dataset
from parlance.eval.report import comparison_requests, render_summary, summarize
from parlance.eval.runner import ItemResult, run_eval
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import (
    GlossaryTerm,
    Mode,
    TermReport,
    TranslationRequest,
    TranslationResult,
    Usage,
)
from parlance.pipeline.factory import build_pipeline
from parlance.pipeline.modes import (
    Variant,
    feature_variant,
    join_label,
    mode_variant,
    parse_mode_variant,
    resolve,
    split_label,
    with_model,
)
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import TranslationPipeline, UnknownModelError
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from tests.fakes import FakeChatModel

ROOT = Path(__file__).resolve().parents[2]
SMOKE = ROOT / "tests" / "fixtures" / "smoke.jsonl"
GLOSSARY_CSV = ROOT / "data" / "glossary.csv"
LOCAL = "ollama_chat/qwen3:8b"


def _named_fake(name: str, reply: Any = str.upper) -> FakeChatModel:
    fake = FakeChatModel(reply)
    fake.name = name  # instance override of the class default
    return fake


# --- labels -------------------------------------------------------------------------


def test_label_splits_on_the_first_at_only() -> None:
    assert split_label("full") == ("full", None)
    assert split_label("full@ollama_chat/qwen3:8b") == ("full", "ollama_chat/qwen3:8b")
    assert split_label("full@a@b") == ("full", "a@b")
    assert join_label("full", None) == "full"
    assert join_label(*split_label("llm[glossary]@hosted_vllm/Qwen/Qwen3-8B")) == (
        "llm[glossary]@hosted_vllm/Qwen/Qwen3-8B"
    )


def test_parse_mode_variant_with_and_without_model() -> None:
    assert parse_mode_variant("full") == mode_variant(Mode.FULL)
    variant = parse_mode_variant(f" full@{LOCAL} ")
    assert variant.label == f"full@{LOCAL}"
    assert variant.model == LOCAL
    assert variant.mode is Mode.FULL
    assert variant.features == mode_variant(Mode.FULL).features
    assert variant.base_label == "full"


@pytest.mark.parametrize(
    ("text", "message"),
    [("full@", "empty model"), ("google@x", "does not use an LLM"), ("fancy", "unknown mode")],
)
def test_parse_mode_variant_rejects(text: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        parse_mode_variant(text)


@pytest.mark.parametrize(
    "variant",
    [
        mode_variant(Mode.PLAIN),
        mode_variant(Mode.GOOGLE),
        feature_variant(["memory", "glossary"]),
        parse_mode_variant(f"full@{LOCAL}"),
        with_model(feature_variant(["glossary"]), LOCAL),
    ],
    ids=lambda v: v.label,
)
def test_resolve_rebuilds_the_label_the_eval_request_carries(variant: Variant) -> None:
    request = TranslationRequest(
        text="x",
        source_lang="en",
        target_lang="th",
        mode=variant.mode or Mode.GLOSSARY,
        features=variant.feature_names,
        model=variant.model,
    )
    assert resolve(request) == variant


# --- pipeline and factory ------------------------------------------------------------


def _pipeline(glossary_terms: list[GlossaryTerm]) -> TranslationPipeline:
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository(glossary_terms),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(ROOT / "src" / "parlance" / "prompts"),
        chat_model=_named_fake("cloud/default"),
        chat_models={LOCAL: _named_fake(LOCAL, str.lower)},
    )


def test_request_model_picks_the_chat_model(glossary_terms: list[GlossaryTerm]) -> None:
    pipeline = _pipeline(glossary_terms)
    base = TranslationRequest(text="Premium", source_lang="en", target_lang="th", mode=Mode.PLAIN)
    default = pipeline.translate(base)
    local = pipeline.translate(base.model_copy(update={"model": LOCAL}))
    assert (default.text, default.model, default.mode) == ("PREMIUM", "cloud/default", "plain")
    assert (local.text, local.model, local.mode) == ("premium", LOCAL, f"plain@{LOCAL}")
    same = pipeline.translate(base.model_copy(update={"model": "cloud/default"}))
    assert same.model == "cloud/default"
    assert pipeline.models == ["cloud/default", LOCAL]


def test_unknown_model_is_refused_before_any_call(glossary_terms: list[GlossaryTerm]) -> None:
    pipeline = _pipeline(glossary_terms)
    request = TranslationRequest(text="Premium", source_lang="en", target_lang="th", model="x/y")
    with pytest.raises(UnknownModelError, match="not configured"):
        pipeline.translate(request)


def test_api_rejects_an_unconfigured_model(
    glossary_terms: list[GlossaryTerm], monkeypatch: pytest.MonkeyPatch
) -> None:
    api.app.dependency_overrides[api.get_pipeline] = lambda: _pipeline(glossary_terms)
    try:
        client = TestClient(api.app)
        body = {"text": "Premium", "source_lang": "en", "target_lang": "th", "mode": "plain"}
        assert client.post("/translate", json=body | {"model": LOCAL}).status_code == 200
        refused = client.post("/translate", json=body | {"model": "openai/gpt-5"})
        assert refused.status_code == 422
        assert "not configured" in refused.json()["detail"]
    finally:
        api.app.dependency_overrides.clear()


def test_each_model_gets_its_own_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    built: dict[str, dict[str, Any]] = {}

    def fake(**kwargs: Any) -> FakeChatModel:
        built[kwargs["model"]] = kwargs
        return _named_fake(kwargs["model"])

    monkeypatch.setattr("parlance.pipeline.factory.LiteLLMChatModel", fake)
    settings = Settings.model_validate(
        {
            "llm_model": "anthropic/claude-sonnet-5-5",
            "llm_api_base": "https://proxy.example/v1",
            "llm_models": ["openai/gpt-5"],
            "llm_api_bases": {"hosted_vllm/Qwen/Qwen3-8B": "http://localhost:8000/v1"},
        }
    )
    pipeline = build_pipeline(settings, glossary_csv=GLOSSARY_CSV, models=[LOCAL, LOCAL])
    assert pipeline.models == [
        "anthropic/claude-sonnet-5-5",
        "openai/gpt-5",
        "hosted_vllm/Qwen/Qwen3-8B",
        LOCAL,
    ]
    assert built["anthropic/claude-sonnet-5-5"]["api_base"] == "https://proxy.example/v1"
    assert built["hosted_vllm/Qwen/Qwen3-8B"]["api_base"] == "http://localhost:8000/v1"
    # The default model's endpoint never leaks to another model.
    assert built[LOCAL]["api_base"] is None
    assert built["openai/gpt-5"]["api_base"] is None


# --- eval and report -----------------------------------------------------------------


def test_cross_model_comparisons_pair_like_modes(glossary_terms: list[GlossaryTerm]) -> None:
    pipeline = _pipeline(glossary_terms)
    variants = [parse_mode_variant(v) for v in ("plain", "glossary", "full")]
    variants += [with_model(v, LOCAL) for v in list(variants)]
    items = load_dataset(SMOKE)[:3]
    results = run_eval(items, variants, pipeline.translate, glossary_terms)
    assert {r.mode for r in results} == {v.label for v in variants}
    requests = {(r.table, r.mode, r.baseline) for r in comparison_requests(summarize(results))}
    assert ("difference", f"full@{LOCAL}", f"glossary@{LOCAL}") in requests
    assert ("difference", "full", "glossary") in requests
    assert ("difference", f"full@{LOCAL}", "glossary") not in requests
    assert ("model", f"full@{LOCAL}", "full") in requests
    assert ("model", f"plain@{LOCAL}", "plain") in requests


def _fake_by_model(**kwargs: Any) -> FakeChatModel:
    model = kwargs["model"]
    return _named_fake(model, str.upper if model == "fake/default" else str.lower)


def test_eval_cli_compares_two_models_in_one_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings.model_validate({"llm_model": "fake/default", "embedder": "hashing"})
    monkeypatch.setattr(eval_cli, "get_settings", lambda: settings)
    monkeypatch.setattr("parlance.pipeline.factory.LiteLLMChatModel", _fake_by_model)
    monkeypatch.setattr(eval_cli, "describe_local_model", lambda *_: None)
    args = ["eval", "--set", str(SMOKE), "--modes", f"full,full@{LOCAL}"]
    args += ["--glossary-csv", str(GLOSSARY_CSV), "--out", str(tmp_path)]
    result = CliRunner().invoke(cli.app, [*args, "--bootstrap-resamples", "50"])
    assert result.exit_code == 0, result.output
    [run_dir] = tmp_path.iterdir()

    summary = (run_dir / "summary.md").read_text(encoding="utf-8")
    assert "## Model comparison" in summary
    assert f"| en->th | full@{LOCAL} | full |" in summary
    assert f"- Also: `{LOCAL}`" in summary

    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["modes"] == ["full", f"full@{LOCAL}"]
    assert manifest["variant_models"] == {"full": "fake/default", f"full@{LOCAL}": LOCAL}
    assert set(manifest["llm_models"]) == {"fake/default", LOCAL}

    comparisons = json.loads((run_dir / "comparisons.json").read_text(encoding="utf-8"))
    model_rows = [c for c in comparisons["comparisons"] if c["table"] == "model"]
    assert {(c["pair"], c["metric"]) for c in model_rows} == {
        (pair, metric) for pair in ("en->th", "th->en") for metric in ("chrf", "term_accuracy")
    }
    assert all(c["mode"] == f"full@{LOCAL}" and c["baseline"] == "full" for c in model_rows)
    assert all(c["n_paired"] > 0 for c in model_rows)

    lines = (run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()
    by_mode = {json.loads(line)["mode"]: json.loads(line)["result"]["model"] for line in lines}
    assert by_mode == {"full": "fake/default", f"full@{LOCAL}": LOCAL}


def test_models_option_runs_every_llm_mode_on_each_model() -> None:
    variants = eval_cli._variants("plain,google", ["glossary"], False, [LOCAL])
    assert [v.label for v in variants] == [
        "plain",
        "google",
        "llm[glossary]",
        f"plain@{LOCAL}",
        f"llm[glossary]@{LOCAL}",
    ]


def test_eval_cli_rejects_a_bad_model_label(tmp_path: Path) -> None:
    result = CliRunner().invoke(cli.app, ["eval", "--set", str(SMOKE), "--modes", "google@x"])
    assert result.exit_code == 2
    assert "does not use an LLM" in result.output


# --- numbering failures (PAR-36) --------------------------------------------------------


def test_summary_counts_numbering_failures_per_variant(
    glossary_terms: list[GlossaryTerm],
) -> None:
    broken = FakeChatModel(keep_numbers=False)
    broken.name = LOCAL
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository(glossary_terms),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(ROOT / "src" / "parlance" / "prompts"),
        chat_model=_named_fake("cloud/default"),
        chat_models={LOCAL: broken},
    )
    item = load_dataset(SMOKE)[0]
    two_sentences = item.model_copy(update={"source": "First sentence. Second sentence."})
    variants = [mode_variant(Mode.PLAIN), parse_mode_variant(f"plain@{LOCAL}")]
    results = run_eval([item, two_sentences], variants, pipeline.translate, glossary_terms)
    rows = {r.mode: r for r in summarize(results)}

    assert (rows["plain"].numbering_failures, rows["plain"].numbering_failure_rate) == (0, 0.0)
    local = rows[f"plain@{LOCAL}"]
    assert (local.numbering_failures, local.numbering_failure_rate) == (2, 1.0)

    manifest = {
        "started_at": "2026-11-07T00:00:00+00:00",
        "dataset": "smoke.jsonl",
        "dataset_sha256": "0" * 64,
        "items": 2,
        "origins": ["synthetic"],
        "llm_model": "cloud/default",
        "llm_temperature": 0.0,
        "prompt_template": "translate.v1@x",
        "git_sha": "abc",
    }
    summary = render_summary(list(rows.values()), manifest)
    assert "Numbering failures" in summary
    assert f"| en->th | plain@{LOCAL} | 2 |" in summary
    assert "| 2 (100%) |" in summary
    assert "| 0 (0%) |" in summary


def test_machine_translation_has_no_numbering_rate() -> None:
    result = TranslationResult(
        text="x",
        mode="google",
        lang_pair="en-GB->th-TH",
        domain="insurance",
        register_id=None,
        model="google/translate-v2-nmt",
        prompt_version=None,
        latency_ms=1,
        usage=Usage(),
        segments=1,
        terms=TermReport(),
    )
    item = ItemResult(
        item_id="x",
        mode="google",
        pair="en->th",
        doc_id="d",
        origin="synthetic",
        source="s",
        reference="r",
        hypothesis="x",
        expected_terms=TermReport(),
        result=result,
    )
    [row] = summarize([item])
    assert row.numbering_failures is None
    assert row.numbering_failure_rate is None


# --- cost for local models (PAR-35) ---------------------------------------------------


class _PricedFake(FakeChatModel):
    def __init__(self, cost: float | None, pricing: str) -> None:
        super().__init__()
        self._cost, self._pricing = cost, pricing

    def complete(self, system: str, user: str) -> Any:
        completion = super().complete(system, user)
        completion.usage = Usage(
            input_tokens=10, output_tokens=5, cost_usd=self._cost, pricing=self._pricing
        )
        return completion


def test_summary_labels_unpriced_and_configured_costs(glossary_terms: list[GlossaryTerm]) -> None:
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository(glossary_terms),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(ROOT / "src" / "parlance" / "prompts"),
        chat_model=_PricedFake(0.002, "provider"),
        chat_models={
            "local/unpriced": _PricedFake(None, "not priced"),
            "local/rated": _PricedFake(0.0005, "configured"),
        },
    )
    items = [i for i in load_dataset(SMOKE) if i.pair_label == "en->th"][:4]
    variants = [mode_variant(Mode.PLAIN)]
    variants += [with_model(mode_variant(Mode.PLAIN), m) for m in ("local/unpriced", "local/rated")]
    rows = {r.mode: r for r in summarize(run_eval(items, variants, pipeline.translate, []))}

    assert rows["plain"].pricing == "provider"
    assert rows["plain"].cost_per_1k_items == pytest.approx(2.0)
    assert rows["plain@local/unpriced"].pricing == "not priced"
    assert rows["plain@local/unpriced"].cost_per_1k_items is None
    assert rows["plain@local/rated"].pricing == "configured"
    assert rows["plain@local/rated"].cost_per_1k_items == pytest.approx(0.5)

    manifest = {
        "started_at": "2026-11-07T00:00:00+00:00",
        "dataset": "smoke.jsonl",
        "dataset_sha256": "0" * 64,
        "items": 4,
        "origins": ["synthetic"],
        "llm_model": "cloud/default",
        "llm_temperature": 0.0,
        "prompt_template": "translate.v1@x",
        "git_sha": "abc",
    }
    summary = render_summary(list(rows.values()), manifest)
    unpriced = next(line for line in summary.splitlines() if "plain@local/unpriced |" in line)
    assert unpriced.endswith("| not priced | not priced |")
    rated = next(line for line in summary.splitlines() if "plain@local/rated |" in line)
    assert rated.endswith("| 0.0020 (configured) | 0.50 (configured) |")
    cloud = next(line for line in summary.splitlines() if line.startswith("| en->th | plain |"))
    assert cloud.endswith("| 0.0080 | 2.00 |")
