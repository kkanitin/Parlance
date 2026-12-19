"""The eval's per-document state and the term-consistency metric (PAR-176)."""

import json
import re
import threading
import time
from pathlib import Path

import pytest
from litellm.exceptions import RateLimitError
from typer.testing import CliRunner

from parlance import cli
from parlance.config import Settings
from parlance.eval import cli as eval_cli
from parlance.eval.consistency import consistency_rows, render_consistency
from parlance.eval.dataset import EvalItem
from parlance.eval.document_state import (
    DocumentFeatureError,
    EvalDocuments,
    check_window_allowed,
    ordered_documents,
)
from parlance.eval.runner import ItemResult, RateLimitBackoff, run_eval
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, Mode, TermReport, Usage
from parlance.pipeline.modes import FEATURES, feature_variant
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import TranslationPipeline
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from parlance.translators.base import ChatCompletion
from tests.fakes import FakeChatModel

PROMPTS = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"
FULL = FEATURES[Mode.FULL].enabled
_LINE = re.compile(r"^\[(\d+)\] (.*)$", re.MULTILINE)
# Wall-clock time of an item differs between two runs.
ITEM_TIMING = {"elapsed_ms": True, "retry_ms": True, "document_context_ms": True}

SOURCES = [
    'Section 1 In this Policy, "Insured" means the person named.',
    "Section 2 The Insured pays the premium.",
    "Section 3 The Insured may cancel.",
    "Section 4 The premium is due monthly.",
]
INSURED = GlossaryTerm(
    term_id="g-insured",
    source_lang="en",
    target_lang="th",
    domain="insurance",
    source_term="insured",
    target_term="ผู้เอาประกันภัย",
    forbidden_variants=["ผู้ถูกประกัน"],
)
PREMIUM = GlossaryTerm(
    term_id="g-premium",
    source_lang="en",
    target_lang="th",
    domain="insurance",
    source_term="premium",
    target_term="เบี้ยประกันภัย",
)


def _items(doc_id: str = "policy") -> list[EvalItem]:
    return [
        EvalItem(
            id=f"{doc_id}-{n}",
            source_lang="en",
            target_lang="th",
            domain="insurance",
            doc_id=doc_id,
            source=text,
            reference=f"REFERENCE {n}",
            origin="synthetic",
        )
        for n, text in enumerate(SOURCES, 1)
    ]


def _write_set(folder: Path, items: list[EvalItem]) -> Path:
    path = folder / "test_set.jsonl"
    path.write_text(
        "".join(i.model_dump_json(by_alias=True) + "\n" for i in items), encoding="utf-8"
    )
    return path


class _Chat:
    """Answers summary, proposal and translation prompts; records translation prompts."""

    name = "fake/document"

    def __init__(self) -> None:
        self.summaries = 0
        self.user_prompts: list[str] = []

    def complete(self, system: str, user: str) -> ChatCompletion:
        if "write a short brief" in system:
            self.summaries += 1
            text = "Purpose: a policy.\nParties: the Insured.\nRegister: formal."
        elif "A document defines the numbered terms" in system:
            text = "\n".join(f"[{n}] ผู้เอาประกันภัย" for n, _ in _LINE.findall(user))
        else:
            self.user_prompts.append(user)
            text = "\n".join(f"[{n}] TH({t})" for n, t in _LINE.findall(user))
        usage = Usage(input_tokens=10, output_tokens=5, cost_usd=0.001)
        return ChatCompletion(text=text, model=self.name, usage=usage)


def _pipeline(chat: _Chat) -> TranslationPipeline:
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository([INSURED, PREMIUM]),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS),
        chat_model=chat,
    )


def _run(
    chat: _Chat, variants: list[str], concurrency: int = 1, **kwargs: object
) -> list[ItemResult]:
    items = _items()
    pipeline = _pipeline(chat)
    documents = EvalDocuments(ordered_documents(items), pipeline.document_context, window_size=1)
    return run_eval(
        items,
        [feature_variant([*FULL, *v.split("+")]) for v in variants],
        pipeline.translate,
        [INSURED, PREMIUM],
        concurrency=concurrency,
        documents=documents,
        **kwargs,  # type: ignore[arg-type]
    )


def _dump(results: list[ItemResult]) -> list[dict[str, object]]:
    return [
        r.model_dump(exclude={"result": {"latency_ms", "timings"}, **ITEM_TIMING}) for r in results
    ]


def test_window_uses_the_models_own_output_never_the_reference() -> None:
    chat = _Chat()
    _run(chat, ["window"])
    assert len(chat.user_prompts) == len(SOURCES)
    second = chat.user_prompts[1]
    assert f"Before:\n<<<\n{SOURCES[0]}\n>>>" in second
    assert f"Your translation of the text before:\n<<<\nTH({SOURCES[0]})\n>>>" in second
    assert f"After:\n<<<\n{SOURCES[2]}\n>>>" in second
    assert not any("REFERENCE" in prompt for prompt in chat.user_prompts)


def test_results_do_not_depend_on_concurrency() -> None:
    variants = ["window", "summary+defined_terms", "summary+defined_terms+window"]
    sequential = _run(_Chat(), variants, concurrency=1)
    concurrent = _run(_Chat(), variants, concurrency=4)
    assert _dump(concurrent) == _dump(sequential)


def test_the_context_cost_is_charged_once_per_variant_to_its_first_item() -> None:
    chat = _Chat()
    results = _run(chat, ["summary", "summary+window"])
    assert chat.summaries == 1  # one call: both variants run on the same model
    by_variant: dict[str, list[ItemResult]] = {}
    for r in results:
        by_variant.setdefault(r.mode, []).append(r)
    for rows in by_variant.values():
        tokens = [r.result.usage.input_tokens for r in rows if r.result]
        assert tokens == [20, 10, 10, 10]  # the first also carries the summary call


def test_the_context_calls_are_counted_on_the_item_charged_with_their_cost() -> None:
    results = _run(_Chat(), ["summary+defined_terms"])

    # The defined term is in the glossary, so only the summary needs a call.
    assert [r.document_context_calls for r in results] == [1, 0, 0, 0]
    first = results[0].result
    assert first is not None
    assert first.usage.input_tokens == 20
    # The step is timed on the item that ran it; a cache hit is no call, so 0; a variant
    # without the step never has it.
    assert results[0].document_context_ms > 0
    assert [r.document_context_ms for r in results[1:]] == [0, 0, 0]
    assert all(r.document_context_ms == 0 for r in _run(_Chat(), ["window"]))


class _SlowSummaryChat(_Chat):
    """A summary call that takes ``seconds``; translation calls rate-limited ``limits`` times."""

    def __init__(self, seconds: float = 0.0, limits: int = 0) -> None:
        super().__init__()
        self._seconds = seconds
        self._limits = limits
        self._lock = threading.Lock()

    def complete(self, system: str, user: str) -> ChatCompletion:
        if "write a short brief" in system:
            time.sleep(self._seconds)
        elif "A document defines the numbered terms" not in system:
            with self._lock:
                limited = self._limits > 0
                self._limits -= limited
            if limited:
                raise RateLimitError(message="slow down", llm_provider="fake", model=self.name)
        return super().complete(system, user)


def test_waiting_for_another_items_context_call_is_not_its_time() -> None:
    # Four items of one document start at once: one makes the summary call, three wait for it.
    results = _run(_SlowSummaryChat(seconds=0.3), ["summary"], concurrency=4)

    assert sum(r.document_context_ms > 0 for r in results) == 1
    assert sum(r.document_context_ms for r in results) < 600  # one call, not four
    waited = [r for r in results if r.document_context_ms == 0]
    assert all(r.elapsed_ms is not None and r.elapsed_ms < 250 for r in waited)
    assert [r.document_context_calls for r in results] == [1, 0, 0, 0]


def test_a_rate_limited_attempt_keeps_the_context_call_it_made() -> None:
    # The first item's summary call succeeds, then its translation is rate-limited once:
    # the retry finds the summary in the cache, but the item made the call.
    results = _run(
        _SlowSummaryChat(seconds=0.2, limits=1),
        ["summary"],
        backoff=RateLimitBackoff(max_retries=2, base_seconds=0.0),
        sleep=lambda _: None,
    )

    first = results[0]
    assert first.rate_limit_retries == 1
    assert first.document_context_ms >= 200
    assert first.elapsed_ms is not None
    assert first.elapsed_ms >= 200
    assert first.retry_ms < 150  # the failed attempt less the summary call
    assert first.document_context_calls == 1
    assert first.result is not None
    assert first.result.usage.input_tokens == 20


class _FailingSummaryChat(_Chat):
    def complete(self, system: str, user: str) -> ChatCompletion:
        if "write a short brief" in system:
            self.summaries += 1
            raise ValueError("server error")
        return super().complete(system, user)


def test_every_failed_context_request_is_counted_on_the_item_that_sent_it() -> None:
    chat = _FailingSummaryChat()
    results = _run(chat, ["summary"])

    # A failed summary is not cached: each item asks again, and each request is a call.
    assert chat.summaries == len(SOURCES)
    assert [r.document_context_calls for r in results] == [1, 1, 1, 1]
    assert all(r.document_context_ms > 0 for r in results)
    assert all(r.error is None for r in results)


def test_the_summary_reaches_every_item() -> None:
    chat = _Chat()
    results = _run(chat, ["summary"])
    assert all(r.error is None for r in results)
    assert chat.summaries == 1


def test_a_window_variant_without_documents_is_refused() -> None:
    pipeline = _pipeline(_Chat())
    with pytest.raises(ValueError, match="need `documents`"):
        run_eval(_items(), [feature_variant([*FULL, "window"])], pipeline.translate, [])


def test_window_neighbours_come_from_the_whole_test_set(tmp_path: Path) -> None:
    path = _write_set(tmp_path, _items())
    documents = EvalDocuments.from_test_set(path, None, window_size=2)
    last = _items()[-1]
    fields = documents.window(last, {"policy-3": "ผลลัพธ์"})
    assert fields["preceding_source"] == SOURCES[1:3]
    assert fields["preceding_target"] == ["ผลลัพธ์"]
    assert fields["following_source"] == []


def test_window_is_refused_on_a_subset(tmp_path: Path) -> None:
    path = _write_set(tmp_path, _items())
    subset = tmp_path / "test_set.s.jsonl"
    subset.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "subsets.json").write_text(
        json.dumps(
            {
                "source": "test_set.jsonl",
                "source_items": 4,
                "seed": 1,
                "strata": [],
                "subsets": {"s": {"file": "test_set.s.jsonl", "items": 4, "sha256": "x"}},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(DocumentFeatureError, match="fixed subset 's'"):
        check_window_allowed(subset, _items())
    check_window_allowed(path, _items())  # the full set is fine


def test_window_is_refused_on_unrelated_sentences(tmp_path: Path) -> None:
    items = _items("fleurs-test")
    path = _write_set(tmp_path, items)
    (tmp_path / "sources.json").write_text(
        json.dumps({"documents": [{"doc_id": "fleurs-test", "format": "fleurs"}]}),
        encoding="utf-8",
    )
    with pytest.raises(DocumentFeatureError, match="fleurs-test are unrelated sentences"):
        check_window_allowed(path, items)


def test_consistency_counts_terms_rendered_one_way() -> None:
    # "insured" in items 1-3: two outputs use the approved rendering, one a forbidden
    # variant; "premium" in items 2 and 4, both with the approved rendering.
    outputs = {
        "policy-1": "ผู้เอาประกันภัย คือ",
        "policy-2": "ผู้เอาประกันภัย ชำระ เบี้ยประกันภัย",
        "policy-3": "ผู้ถูกประกัน ยกเลิก",
        "policy-4": "เบี้ยประกันภัย รายเดือน",
    }
    results = [
        ItemResult(
            item_id=i.id,
            mode="full",
            pair=i.pair_label,
            doc_id=i.doc_id,
            origin="synthetic",
            source=i.source,
            reference=i.reference,
            hypothesis=outputs[i.id],
            expected_terms=TermReport(),
            result=None,
        )
        for i in _items()
    ]
    [row] = consistency_rows(results, [INSURED, PREMIUM], {})
    assert (row.terms, row.one_way) == (2, 1)
    assert row.share == 0.5
    by_term = {t.source_term: t for t in row.terms_detail}
    assert by_term["insured"].renderings == ["ผู้เอาประกันภัย", "ผู้เอาประกันภัย", "ผู้ถูกประกัน"]
    assert by_term["premium"].one_way
    rendered = "\n".join(render_consistency([{**row.model_dump(), "share": row.share}]))
    assert "| `full` | en->th | policy | 2 | 1 | 50% | 1.50 |" in rendered


def test_an_unrecognised_rendering_is_not_one_way() -> None:
    results = [
        ItemResult(
            item_id=i.id,
            mode="full",
            pair=i.pair_label,
            doc_id=i.doc_id,
            origin="synthetic",
            source=i.source,
            reference=i.reference,
            hypothesis="ไม่มีคำศัพท์",
            expected_terms=TermReport(),
            result=None,
        )
        for i in _items()
    ]
    rows = consistency_rows(results, [INSURED], {})
    assert rows[0].one_way == 0


def test_eval_cli_records_document_context_and_consistency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    smoke = Path(__file__).resolve().parents[1] / "fixtures" / "smoke.jsonl"
    glossary_csv = Path(__file__).resolve().parents[2] / "data" / "glossary.csv"
    settings = Settings.model_validate({"embedder": "hashing", "window_size": 1})
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setattr(eval_cli, "get_settings", lambda: settings)
    monkeypatch.setattr("parlance.pipeline.factory.LiteLLMChatModel", lambda **_: FakeChatModel())
    args = ["eval", "--set", str(smoke), "--modes", "glossary", "--quiet"]
    args += ["--features", "glossary,summary,window", "--glossary-csv", str(glossary_csv)]
    args += ["--out", str(tmp_path), "--concurrency", "3"]
    result = CliRunner().invoke(cli.app, args)
    assert result.exit_code == 0, result.output
    [run_dir] = tmp_path.iterdir()
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    context = manifest["document_context"]
    assert context["variants"] == ["llm[glossary+summary+window]"]
    assert context["window_size"] == 1
    assert context["prompt_template"].startswith("translate.v2@")
    assert {d["doc_id"] for d in context["documents"]} == {
        "SYN-POL-1",
        "SYN-POL-2",
        "SYN-POL-3",
        "SYN-EMAIL-1",
        "SYN-EMAIL-2",
        "SYN-EMAIL-3",
    }
    assert isinstance(manifest["consistency"], list)
