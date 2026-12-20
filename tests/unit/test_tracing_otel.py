"""PAR-216: OpenTelemetry tracing. Spans go to an in-memory exporter, never the network.

Nothing here calls `create_otel_tracer` for real: it sets the process-wide tracer provider
and instruments httpx and SQLAlchemy for every later test on the worker.
"""

import json
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import httpx
import litellm
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry.instrumentation.httpx import SyncOpenTelemetryTransport
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode

from parlance import otel_tracer
from parlance.config import Settings
from parlance.errors import ModelCallError
from parlance.eval.dataset import load_dataset
from parlance.eval.document_state import EvalDocuments, ordered_documents
from parlance.eval.runner import ItemResult, run_eval
from parlance.eval.scorecard import score_run
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import Mode, TranslationRequest
from parlance.otel_scrub import ScrubbingSpanExporter
from parlance.otel_tracer import OtelTracer, instrument_app, strip_query
from parlance.pipeline.modes import feature_variant
from parlance.pipeline.runner import TranslationPipeline
from parlance.tracing import NoopTracer, Tracer, TracingConfigError, build_tracer
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from parlance.translators.base import ChatCompletion
from tests.eval_runs import SMOKE, eval_run
from tests.fakes import ScriptedChatModel
from tests.scoring_fakes import build_scorer
from tests.unit.test_eval_document_context import (
    FULL,
    INSURED,
    PREMIUM,
    PROMPTS,
    SOURCES,
    _Chat,
    _dump,
    _items,
)
from tests.unit.test_refine_pipeline import TEXT as REFINE_TEXT
from tests.unit.test_refine_pipeline import _pipeline as refine_pipeline
from tests.unit.test_refine_pipeline import _request as refine_request
from tests.unit.test_refine_pipeline import flag_money

RUN_ID = "20261219T120000Z"
STAGES = {"retrieve", "translate", "check"}


@pytest.fixture
def exporter() -> InMemorySpanExporter:
    return InMemorySpanExporter()


def _provider(exporter: InMemorySpanExporter) -> TracerProvider:
    """A provider that exports as `otlp_provider`'s does: through the scrubbing exporter."""
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(ScrubbingSpanExporter(exporter)))
    return provider


@pytest.fixture
def tracer(exporter: InMemorySpanExporter) -> Iterator[OtelTracer]:
    provider = _provider(exporter)
    yield OtelTracer(provider)
    provider.shutdown()


def _pipeline(chat: _Chat, tracer: Tracer) -> TranslationPipeline:
    from parlance.prompt_template import PromptBuilder  # noqa: PLC0415

    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository([INSURED, PREMIUM]),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS),
        chat_model=chat,
        tracer=tracer,
    )


def _eval(
    tracer: Tracer, chat: _Chat, variants: Sequence[str], concurrency: int = 1
) -> list[ItemResult]:
    items = _items("policy") + _items("claim")
    pipeline = _pipeline(chat, tracer)
    documents = EvalDocuments(ordered_documents(items), pipeline.document_context, window_size=1)
    return run_eval(
        items,
        [feature_variant([*FULL, *v.split("+")]) for v in variants],
        pipeline.translate,
        [INSURED, PREMIUM],
        concurrency=concurrency,
        documents=documents,
        tracer=tracer,
        run_id=RUN_ID,
    )


def _by_id(spans: Sequence[ReadableSpan]) -> dict[int, ReadableSpan]:
    return {span.context.span_id: span for span in spans}


def _parent(span: ReadableSpan, spans: dict[int, ReadableSpan]) -> ReadableSpan | None:
    return None if span.parent is None else spans.get(span.parent.span_id)


def _everything_sent(spans: Sequence[ReadableSpan]) -> str:
    """Every value a backend receives: names, attributes, status, events, resource."""
    return json.dumps(
        [
            {
                "name": span.name,
                "attributes": dict(span.attributes or {}),
                "status": span.status.description,
                "events": [(e.name, dict(e.attributes or {})) for e in span.events],
                "resource": dict(span.resource.attributes),
            }
            for span in spans
        ],
        ensure_ascii=False,
        default=str,
    )


def test_an_eval_run_traces_document_then_item_then_translation_then_stages(
    tracer: OtelTracer, exporter: InMemorySpanExporter
) -> None:
    _eval(tracer, _Chat(), ["summary+window"])
    spans = exporter.get_finished_spans()
    by_id = _by_id(spans)
    documents = [s for s in spans if s.name == "document"]
    # One trace per (variant, document, direction), every span of it ended.
    assert sorted(str(dict(d.attributes or {})["parlance.doc_id"]) for d in documents) == [
        "claim",
        "policy",
    ]
    assert all(d.parent is None for d in documents)
    assert len({d.context.trace_id for d in documents}) == 2
    for item_span in (s for s in spans if s.name == "item"):
        assert _parent(item_span, by_id) in documents
    for translate in (s for s in spans if s.name == "translate"):
        parent = _parent(translate, by_id)
        assert parent is not None
        assert parent.name == "item"
        assert translate.context.trace_id == parent.context.trace_id
    stages = [s for s in spans if (s.attributes or {}).get("parlance.stage") in STAGES]
    assert {_parent(s, by_id).name for s in stages} <= {"translate"}  # type: ignore[union-attr]
    assert len([s for s in spans if s.name == "item"]) == 2 * len(SOURCES)


@pytest.mark.parametrize("concurrency", [1, 4])
def test_each_translation_nests_under_its_own_item(
    tracer: OtelTracer, exporter: InMemorySpanExporter, concurrency: int
) -> None:
    _eval(tracer, _Chat(), ["summary+window", "summary"], concurrency=concurrency)
    spans = exporter.get_finished_spans()
    by_id = _by_id(spans)
    translations = [s for s in spans if s.name == "translate"]
    assert len(translations) == 2 * 2 * len(SOURCES)
    for translate in translations:
        item = _parent(translate, by_id)
        assert item is not None
        attributes, item_attributes = dict(translate.attributes or {}), dict(item.attributes or {})
        assert attributes["parlance.item_id"] == item_attributes["parlance.item_id"]
        assert attributes["parlance.variant"] == item_attributes["parlance.variant"]


def test_spans_carry_the_run_ids_stages_tokens_and_cost(
    tracer: OtelTracer, exporter: InMemorySpanExporter
) -> None:
    _eval(tracer, _Chat(), ["summary"])
    spans = exporter.get_finished_spans()
    [item, *_] = [dict(s.attributes or {}) for s in spans if s.name == "item"]
    assert item["parlance.run_id"] == RUN_ID
    assert item["parlance.direction"] == "en->th"
    assert {"parlance.item_id", "parlance.doc_id", "parlance.elapsed_ms"} <= set(item)
    [translate, *_] = [dict(s.attributes or {}) for s in spans if s.name == "translate"]
    assert translate["session.id"] == RUN_ID
    assert translate["parlance.direction"] == "en->th"
    assert translate["parlance.lang_pair"] == "en-GB->th-TH"
    assert "summary" in translate["parlance.features"]  # type: ignore[operator]
    assert translate["parlance.input_tokens"] == 10
    assert translate["parlance.cost_usd"] == pytest.approx(0.001)
    assert translate["parlance.prompt_version"]
    [call, *_] = [dict(s.attributes or {}) for s in spans if s.name == "model_call"]
    assert call["parlance.stage"] == "translate"
    assert call["gen_ai.request.model"] == "fake/document"
    assert call["gen_ai.provider.name"] == "fake"
    assert call["gen_ai.usage.input_tokens"] == 10
    assert call["gen_ai.usage.output_tokens"] == 5
    assert call["parlance.cost_usd"] == pytest.approx(0.001)
    assert call["parlance.prompt_version"] == translate["parlance.prompt_version"]
    stages = {dict(s.attributes or {}).get("parlance.stage") for s in spans}
    assert {"retrieve", "translate", "check"} <= stages


def test_no_span_carries_source_translation_prompt_or_error_text(
    tracer: OtelTracer, exporter: InMemorySpanExporter
) -> None:
    """Content capture is not an option here: `PARLANCE_TRACE_CONTENT` is Langfuse's."""
    chat = _Chat()
    results = _eval(tracer, chat, ["summary+window", "defined_terms"])
    refine = refine_pipeline(
        critic=ScriptedChatModel(flag_money, name="fake/critic"), tracer=tracer
    ).translate(refine_request(["glossary", "refine"]))

    class Leaky:
        name = "fake/leaky"

        def complete(self, system: str, user: str) -> ChatCompletion:
            raise RuntimeError(f"rejected: {user}")  # providers echo the request

    failing = _pipeline(_Chat(), tracer)
    failing._chat = Leaky()
    with pytest.raises(ModelCallError, match="rejected"):
        failing.translate(
            TranslationRequest(
                text=SOURCES[0], source_lang="en", target_lang="th", mode=Mode.GLOSSARY
            )
        )

    sent = _everything_sent(exporter.get_finished_spans())
    texts = [*SOURCES, REFINE_TEXT, *chat.user_prompts, "Purpose: a policy"]
    texts += [r.hypothesis for r in results if r.hypothesis]
    texts += [refine.text, *(s.translation or "" for s in refine.segment_signals)]
    for text in filter(None, texts):
        assert text not in sent
    for fragment in ("TH(", "Insured pays", "rejected", "premium is due"):
        assert fragment not in sent


def test_a_failing_stage_records_its_error_type_only(
    tracer: OtelTracer, exporter: InMemorySpanExporter
) -> None:
    with pytest.raises(ModelCallError), tracer.span("model_call", kind="generation"):
        raise ModelCallError(f"RuntimeError: provider refused {SOURCES[0]}")
    [span] = exporter.get_finished_spans()
    assert span.status.status_code is StatusCode.ERROR
    assert span.status.description == "ModelCallError"
    assert dict(span.attributes or {})["error.type"] == "ModelCallError"
    assert span.events == ()  # no exception event: its message and stack trace hold text


def test_record_content_is_dropped(tracer: OtelTracer, exporter: InMemorySpanExporter) -> None:
    with tracer.span("translate") as span:
        span.record_content(input=SOURCES[0], output="แปล")
    [exported] = exporter.get_finished_spans()
    assert SOURCES[0] not in _everything_sent([exported])


def test_the_scorers_critique_is_the_judge(
    tracer: OtelTracer, exporter: InMemorySpanExporter
) -> None:
    with tracer.span("score"), tracer.span("critique", kind="generation", stage="judge"):
        pass
    with tracer.span("critique", kind="generation"):
        pass
    stages = [dict(s.attributes or {})["parlance.stage"] for s in exporter.get_finished_spans()]
    assert stages == ["judge", "judge", "critique"]


def test_a_request_url_loses_its_query_so_an_api_key_never_reaches_a_span(
    exporter: InMemorySpanExporter,
) -> None:
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    transport = SyncOpenTelemetryTransport(
        httpx.MockTransport(lambda request: httpx.Response(200)),
        tracer_provider=provider,
        request_hook=strip_query,
    )
    with httpx.Client(transport=transport) as client:
        client.post("https://example.test/v1/models/m:generate?key=SECRET-KEY&alt=sse")
    [span] = exporter.get_finished_spans()
    assert "SECRET-KEY" not in _everything_sent([span])
    attributes = dict(span.attributes or {})
    assert "https://example.test/v1/models/m:generate" in attributes.values()


def test_the_api_gets_server_spans_without_bodies(exporter: InMemorySpanExporter) -> None:
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    app = FastAPI()

    @app.post("/translate")
    def translate(body: dict[str, str]) -> dict[str, str]:
        return {"translation": body["text"].upper()}

    instrument_app(app, provider)
    response = TestClient(app).post("/translate", json={"text": SOURCES[0]})
    assert response.status_code == 200
    spans = exporter.get_finished_spans()
    assert [s.name for s in spans] == ["POST /translate"]
    assert SOURCES[0] not in _everything_sent(spans)
    assert SOURCES[0].upper() not in _everything_sent(spans)


def test_a_request_url_keeps_its_user_name_and_password_masked(
    exporter: InMemorySpanExporter,
) -> None:
    transport = SyncOpenTelemetryTransport(
        httpx.MockTransport(lambda request: httpx.Response(200)),
        tracer_provider=_provider(exporter),
        request_hook=strip_query,
    )
    with httpx.Client(transport=transport) as client:
        client.post("https://user:TOKEN@llm.internal/openai/x?api-version=2024-10-01")
    [span] = exporter.get_finished_spans()
    sent = _everything_sent([span])
    assert "TOKEN" not in sent
    assert "api-version" not in sent
    assert "https://llm.internal/openai/x" in dict(span.attributes or {}).values()


class _FailingCursor:
    """A driver cursor whose statement fails the way Postgres reports a bad row."""

    def execute(self, query: str, params: object = None) -> None:
        raise ValueError(f"null value violates not-null constraint; DETAIL: ({SOURCES[0]})")

    def close(self) -> None:
        pass


class _Connection:
    def cursor(self) -> _FailingCursor:
        return _FailingCursor()


def test_a_failing_sql_statement_sends_its_error_type_only(
    exporter: InMemorySpanExporter,
) -> None:
    # The dbapi instrumentation (under psycopg's) records the exception's message, stack
    # trace and status description by default; the exporter takes them out.
    from opentelemetry.instrumentation.dbapi import instrument_connection  # noqa: PLC0415

    connection = instrument_connection(
        "psycopg", _Connection(), "postgresql", tracer_provider=_provider(exporter)
    )
    with pytest.raises(ValueError, match="DETAIL"):
        connection.cursor().execute("INSERT INTO glossary_terms VALUES (%s)", (SOURCES[0],))
    [span] = exporter.get_finished_spans()
    assert SOURCES[0] not in _everything_sent([span])
    assert "DETAIL" not in _everything_sent([span])
    assert span.events == ()
    assert (span.status.status_code, span.status.description) == (StatusCode.ERROR, "ValueError")


def test_an_api_error_sends_neither_its_message_nor_the_caller(
    exporter: InMemorySpanExporter,
) -> None:
    app = FastAPI()

    @app.post("/translate")
    def translate(body: dict[str, str]) -> dict[str, str]:
        raise RuntimeError(f"provider said: {body['text']}")

    instrument_app(app, _provider(exporter))
    client = TestClient(app, raise_server_exceptions=False)
    response = client.post(
        "/translate?q=SECRET-QUERY",
        json={"text": SOURCES[0]},
        headers={"user-agent": "Mozilla/5.0 (Reviewer laptop)"},
    )
    assert response.status_code == 500
    [span] = exporter.get_finished_spans()
    sent = _everything_sent([span])
    for secret in (SOURCES[0], "provider said", "Traceback", "SECRET-QUERY", "Mozilla"):
        assert secret not in sent
    attributes = dict(span.attributes or {})
    assert not {"net.peer.ip", "client.address", "http.user_agent", "http.host"} & set(attributes)
    assert attributes["http.route"] == "/translate"
    assert span.status.status_code is StatusCode.ERROR
    assert span.status.description in (None, "RuntimeError")


def test_instrumenting_postgres_closes_the_connections_opened_before(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from parlance import db  # noqa: PLC0415

    db.get_engine.cache_clear()
    otel_tracer.drop_pooled_connections()
    assert db.get_engine.cache_info().currsize == 0  # never builds an engine itself

    engine = db.get_engine()  # no connection yet: SQLAlchemy connects on first use
    disposed: list[bool] = []
    monkeypatch.setattr(engine, "dispose", lambda: disposed.append(True))
    try:
        otel_tracer.drop_pooled_connections()
    finally:
        db.get_engine.cache_clear()
    assert disposed == [True]


def test_the_api_is_not_instrumented_without_an_endpoint() -> None:
    app = FastAPI()
    otel_tracer.instrument_api(app, Settings())
    assert app.user_middleware == []


# Which tracer `build_tracer` picks. `otlp_provider` is replaced: the real one is global.


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    calls: list[tuple[str, str]] = []

    def fake(endpoint: str, service_name: str) -> TracerProvider:
        calls.append((endpoint, service_name))
        return TracerProvider()

    monkeypatch.setattr(otel_tracer, "otlp_provider", fake)
    monkeypatch.setattr(litellm, "turn_off_message_logging", False)
    return calls


def test_an_otlp_endpoint_turns_opentelemetry_tracing_on(
    monkeypatch: pytest.MonkeyPatch, provider: list[tuple[str, str]]
) -> None:
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4318/")
    assert isinstance(build_tracer(Settings()), OtelTracer)
    assert provider == [("http://localhost:4318/v1/traces", "parlance")]
    assert litellm.turn_off_message_logging is True


def test_the_traces_endpoint_is_used_as_is(
    monkeypatch: pytest.MonkeyPatch, provider: list[tuple[str, str]]
) -> None:
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://ignored:4318")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "http://jaeger:4318/v1/traces")
    monkeypatch.setenv("OTEL_SERVICE_NAME", "parlance-eval")
    build_tracer(Settings())
    assert provider == [("http://jaeger:4318/v1/traces", "parlance-eval")]


@pytest.mark.parametrize(
    "environment",
    [{}, {"OTEL_EXPORTER_OTLP_ENDPOINT": "http://localhost:4318", "OTEL_SDK_DISABLED": "true"}],
)
def test_without_an_endpoint_or_with_the_sdk_disabled_nothing_is_traced(
    monkeypatch: pytest.MonkeyPatch, provider: list[tuple[str, str]], environment: dict[str, str]
) -> None:
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    assert isinstance(build_tracer(Settings()), NoopTracer)
    assert provider == []


def test_langfuse_and_opentelemetry_together_are_refused(
    monkeypatch: pytest.MonkeyPatch, provider: list[tuple[str, str]]
) -> None:
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4318")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk")
    with pytest.raises(TracingConfigError, match="set only one"):
        build_tracer(Settings())


def test_a_missing_exporter_is_a_configuration_error(monkeypatch: pytest.MonkeyPatch) -> None:
    import builtins  # noqa: PLC0415

    real_import = builtins.__import__

    def no_exporter(name: str, *args: Any, **kwargs: Any) -> Any:
        if name.startswith("opentelemetry.exporter"):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_exporter)
    otel_tracer.otlp_provider.cache_clear()
    with pytest.raises(TracingConfigError, match="uv sync --extra otel"):
        otel_tracer.otlp_provider("http://localhost:4318/v1/traces", "parlance")


def test_results_are_the_same_with_and_without_tracing(tracer: OtelTracer) -> None:
    traced = _eval(tracer, _Chat(), ["summary+window"])
    plain = _eval(NoopTracer(), _Chat(), ["summary+window"])
    assert _dump(traced) == _dump(plain)


def test_eval_score_traces_the_judge_per_item_without_text(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    tracer: OtelTracer,
    exporter: InMemorySpanExporter,
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch, modes="glossary")
    items = {i.id: i for i in load_dataset(SMOKE)}
    results = [
        ItemResult.model_validate_json(line)
        for line in (run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    score_run(results, items, build_scorer(tracer=tracer), tracer=tracer, run_id=run_dir.name)
    spans = exporter.get_finished_spans()
    scores = [dict(s.attributes or {}) for s in spans if s.name == "score"]
    assert {(a["parlance.item_id"], a["parlance.run_id"]) for a in scores} == {
        (r.item_id, run_dir.name) for r in results
    }
    critiques = [dict(s.attributes or {}) for s in spans if s.name == "critique"]
    assert critiques
    assert {a["parlance.stage"] for a in critiques} == {"judge"}
    sent = _everything_sent(spans)
    for item in items.values():
        assert item.source not in sent
        assert item.reference not in sent
