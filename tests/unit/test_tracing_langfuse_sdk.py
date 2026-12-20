"""The real Langfuse SDK, offline (spans go to an in-memory exporter).

The other tracing tests use `FakeLangfuseClient`; this checks the fake's
assumptions against the SDK: what is exported, how metadata merges, that
trace attributes reach every span, and that no text leaks by default.
Skipped without the ``langfuse`` extra.
"""

import contextlib
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast

import pytest

pytest.importorskip("langfuse")

from langfuse import Langfuse, is_langfuse_span, propagate_attributes
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)

from parlance.errors import ModelCallError
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.langfuse_tracer import LangfuseClient, LangfuseTracer, PropagateAttributes
from parlance.models import GlossaryTerm, Mode, TranslationRequest
from parlance.pipeline.runner import TranslationPipeline
from parlance.prompt_template import PromptBuilder
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from parlance.translators.base import ChatCompletion
from tests.fakes import FakeChatModel

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"
SOURCE = "Mr Somchai Jaidee was admitted to hospital for dengue fever."


class LeakyBrokenChatModel:
    name = "fake/leaky"

    def complete(self, system: str, user: str) -> ChatCompletion:
        raise RuntimeError(f"bad request: {user}")


def _run(
    glossary_terms: list[GlossaryTerm], *, content: bool, chat: object = None
) -> Sequence[ReadableSpan]:
    exporter = InMemorySpanExporter()
    client = Langfuse(
        public_key=f"pk-lf-{uuid.uuid4()}",  # a fresh client, not one cached by key
        secret_key="sk-lf-test",
        base_url="http://127.0.0.1:9",
        should_export_span=is_langfuse_span,
        span_exporter=exporter,
    )
    tracer = LangfuseTracer(
        cast(LangfuseClient, client),
        cast(PropagateAttributes, propagate_attributes),
        content=content,
    )
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository(glossary_terms + reverse_terms(glossary_terms)),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=chat or FakeChatModel(),  # type: ignore[arg-type]
        tracer=tracer,
    )
    request = TranslationRequest(text=SOURCE, source_lang="en", target_lang="th", mode=Mode.FULL)
    with (
        tracer.trace_attributes(session_id="RUN-1", tags=["eval"], metadata={"item_id": "i-1"}),
        contextlib.suppress(ModelCallError),
    ):
        pipeline.translate(request)
    tracer.flush()
    spans: Sequence[ReadableSpan] = exporter.get_finished_spans()
    return spans


def _by_name(spans: Sequence[ReadableSpan]) -> dict[str, ReadableSpan]:
    return {span.name: span for span in spans}


def _attributes(span: ReadableSpan) -> dict[str, Any]:
    return dict(span.attributes or {})


def test_real_sdk_exports_one_nested_trace_with_run_attributes(
    glossary_terms: list[GlossaryTerm],
) -> None:
    spans = _by_name(_run(glossary_terms, content=False))
    root = spans.pop("translate")
    assert root.parent is None
    assert set(spans) == {
        "segment",
        "glossary_lookup",
        "translation_memory_retrieval",
        "build_prompt",
        "model_call",
        "post_check",
    }
    assert all(
        span.parent and span.parent.span_id == root.context.span_id for span in spans.values()
    )
    for span in [root, *spans.values()]:
        assert _attributes(span)["session.id"] == "RUN-1"
    # Metadata set at creation and added later both survive (per-key attributes).
    root_attributes = _attributes(root)
    assert root_attributes["langfuse.observation.metadata.mode"] == '"full"'
    assert root_attributes["langfuse.observation.metadata.segments"] == "1"
    call = _attributes(spans["model_call"])
    assert call["langfuse.observation.type"] == "generation"
    assert call["langfuse.observation.model.name"] == "fake/echo"
    assert "langfuse.observation.metadata.prompt_version" in call
    assert "langfuse.observation.metadata.latency_ms" in call


def test_real_sdk_sends_no_text_by_default_even_on_failure(
    glossary_terms: list[GlossaryTerm],
) -> None:
    for chat in (None, LeakyBrokenChatModel()):
        spans = _run(glossary_terms, content=False, chat=chat)
        for span in spans:
            assert "Somchai" not in repr(_attributes(span))
            assert not span.events  # no exception event with the provider's message


def test_real_sdk_sends_text_when_opted_in(glossary_terms: list[GlossaryTerm]) -> None:
    spans = _by_name(_run(glossary_terms, content=True, chat=LeakyBrokenChatModel()))
    assert "Somchai" in repr(_attributes(spans["model_call"]))
