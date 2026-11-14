"""PAR-59: no customer text reaches the tracing service unless content tracing is on."""

import contextlib
from pathlib import Path

import pytest

from parlance.config import Settings
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.langfuse_tracer import LangfuseTracer
from parlance.models import GlossaryTerm, Mode, TranslationRequest
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import ModelCallError, TranslationPipeline
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from parlance.translators.base import ChatCompletion
from tests.fakes import FakeChatModel, FakeLangfuseClient, FakeSegmentTranslator

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"
# A claims-letter sentence: personal and health data that must not leave by default.
SOURCE = "Mr Somchai Jaidee was admitted to hospital for dengue fever on 3 May."


class LeakyBrokenChatModel:
    """Fails with an error that echoes the request, as provider errors can."""

    name = "fake/leaky"

    def complete(self, system: str, user: str) -> ChatCompletion:
        raise RuntimeError(f"bad request: {user}")


def _run(
    glossary_terms: list[GlossaryTerm],
    *,
    content: bool,
    mode: Mode = Mode.FULL,
    chat: object = None,
) -> FakeLangfuseClient:
    client = FakeLangfuseClient()
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository(glossary_terms + reverse_terms(glossary_terms)),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=chat or FakeChatModel(),  # type: ignore[arg-type]
        machine_translator=FakeSegmentTranslator(),
        tracer=LangfuseTracer(client, client.propagate_attributes, content=content),
    )
    request = TranslationRequest(
        text=SOURCE, source_lang="en", target_lang="th", mode=mode, context_before="Dear Sir,"
    )
    with contextlib.suppress(ModelCallError):  # a failing call must not leak either
        pipeline.translate(request)
    return client


def _sent(client: FakeLangfuseClient) -> str:
    """Everything the fake client received, as one string."""
    return repr([(o.kwargs, o.updates) for o in client.observations])


@pytest.mark.parametrize("mode", [Mode.PLAIN, Mode.FULL, Mode.GOOGLE])
def test_no_text_is_sent_by_default(glossary_terms: list[GlossaryTerm], mode: Mode) -> None:
    client = _run(glossary_terms, content=False, mode=mode)
    sent = _sent(client)
    for fragment in ("Somchai", "dengue", "SOMCHAI", "iahcmoS", "Dear Sir", "Translate"):
        assert fragment not in sent
    for observation in client.observations:
        for fields in [observation.kwargs, *observation.updates]:
            assert fields.get("input") is None
            assert fields.get("output") is None


def test_failed_call_sends_only_the_error_type_by_default(
    glossary_terms: list[GlossaryTerm],
) -> None:
    client = _run(glossary_terms, content=False, chat=LeakyBrokenChatModel())
    sent = _sent(client)
    assert "Somchai" not in sent
    [call] = [o for o in client.observations if o.name == "model_call"]
    assert {"level": "ERROR", "status_message": "ModelCallError (RuntimeError)"} in call.updates


def test_opt_in_sends_source_prompt_and_output(glossary_terms: list[GlossaryTerm]) -> None:
    client = _run(glossary_terms, content=True)
    [trace] = client.traces()
    [sent] = [u for u in trace.updates if "input" in u]
    assert sent["input"] == SOURCE
    assert "SOMCHAI" in sent["output"]
    [call] = [o for o in client.observations if o.name == "model_call"]
    [content] = [u for u in call.updates if "input" in u]
    assert SOURCE in content["input"]["user"]
    assert content["input"]["system"]
    assert "SOMCHAI" in content["output"]


def test_opt_in_sends_the_provider_error_message(glossary_terms: list[GlossaryTerm]) -> None:
    client = _run(glossary_terms, content=True, chat=LeakyBrokenChatModel())
    [call] = [o for o in client.observations if o.name == "model_call"]
    [error] = [u for u in call.updates if u.get("level") == "ERROR"]
    assert "Somchai" in error["status_message"]


def test_content_tracing_is_off_unless_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PARLANCE_TRACE_CONTENT")
    assert Settings(_env_file=None).trace_content is False
    monkeypatch.setenv("PARLANCE_TRACE_CONTENT", "true")
    assert Settings().trace_content is True
