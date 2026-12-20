"""PAR-58: one trace per translation, model usage on the model call, eval run grouping."""

from pathlib import Path
from typing import Any

import pytest

from parlance.errors import ModelCallError
from parlance.eval.dataset import load_dataset
from parlance.eval.runner import run_eval
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.langfuse_tracer import LangfuseTracer, usage_details
from parlance.models import GlossaryTerm, Mode, TranslationRequest, TranslationResult, Usage
from parlance.pipeline.runner import TranslationPipeline
from parlance.prompt_template import PromptBuilder
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from parlance.translators.base import ChatCompletion
from tests.fakes import FakeChatModel, FakeLangfuseClient, FakeObservation, ScriptedChatModel
from tests.unit.test_refine_pipeline import CRITIC_USAGE, REFINE_USAGE
from tests.unit.test_refine_pipeline import _pipeline as refine_pipeline
from tests.unit.test_refine_pipeline import _request as refine_request

ROOT = Path(__file__).resolve().parents[2]
PROMPTS_DIR = ROOT / "src" / "parlance" / "prompts"
SMOKE = ROOT / "tests" / "fixtures" / "smoke.jsonl"
STAGES = [
    "segment",
    "glossary_lookup",
    "translation_memory_retrieval",
    "build_prompt",
    "model_call",
    "post_check",
]


class BrokenChatModel:
    name = "fake/broken"

    def complete(self, system: str, user: str) -> ChatCompletion:
        raise RuntimeError("provider said no")


def _pipeline(
    terms: list[GlossaryTerm], client: FakeLangfuseClient, chat: object = None
) -> TranslationPipeline:
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository(terms + reverse_terms(terms)),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=chat or FakeChatModel(),  # type: ignore[arg-type]
        tracer=LangfuseTracer(client, client.propagate_attributes),
    )


def _request(mode: Mode = Mode.FULL) -> TranslationRequest:
    return TranslationRequest(
        text="The insured must pay the premium. Read your policy.",
        source_lang="en",
        target_lang="th",
        mode=mode,
    )


def _metadata(observation: FakeObservation) -> dict[str, object]:
    merged = dict(observation.kwargs.get("metadata") or {})
    for update in observation.updates:
        merged |= update.get("metadata", {})
    return merged


def test_one_translation_is_one_trace_with_every_stage(
    glossary_terms: list[GlossaryTerm],
) -> None:
    client = FakeLangfuseClient()
    result = _pipeline(glossary_terms, client).translate(_request())
    [trace] = client.traces()
    assert trace.name == "translate"
    assert [o.name for o in client.children(trace)] == STAGES
    assert len(client.observations) == 1 + len(STAGES)  # nothing nested deeper or lost
    metadata = _metadata(trace)
    assert metadata["mode"] == "full"
    assert metadata["model"] == result.model
    assert metadata["segments"] == 2
    assert metadata["terms_hit"] == len(result.terms.hit)


def test_model_call_is_a_generation_with_model_tokens_cost_and_latency(
    glossary_terms: list[GlossaryTerm],
) -> None:
    client = FakeLangfuseClient()
    result = _pipeline(glossary_terms, client).translate(_request(Mode.GLOSSARY))
    [call] = [o for o in client.observations if o.name == "model_call"]
    assert call.kwargs["as_type"] == "generation"
    assert {"model": "fake/echo", "usage_details": {"input": 10, "output": 5}} | {
        "cost_details": {"total": 0.001}
    } in call.updates
    metadata = _metadata(call)
    assert metadata["mode"] == "glossary"
    assert metadata["latency_ms"] == result.latency_ms
    assert str(metadata["prompt_version"]).startswith("translate.v1")
    others = [o for o in client.observations if o.name != "model_call"]
    assert all(o.kwargs["as_type"] == "span" for o in others)


def test_failed_model_call_is_still_traced(glossary_terms: list[GlossaryTerm]) -> None:
    client = FakeLangfuseClient()
    with pytest.raises(ModelCallError):
        _pipeline(glossary_terms, client, BrokenChatModel()).translate(_request())
    [trace] = client.traces()
    assert [o.name for o in client.children(trace)] == STAGES[:-1]


def test_unpriced_call_sends_no_cost_so_langfuse_does_not_invent_one() -> None:
    assert usage_details(Usage(input_tokens=100, output_tokens=7)) == {"input": 100, "output": 7}


def test_cached_tokens_are_split_out_of_input_so_the_total_is_right() -> None:
    usage = Usage(
        input_tokens=1000,
        output_tokens=50,
        cache_read_input_tokens=800,
        cache_creation_input_tokens=100,
    )
    details = usage_details(usage)
    assert details == {
        "input": 100,
        "output": 50,
        "cache_read_input_tokens": 800,
        "cache_creation_input_tokens": 100,
    }
    assert sum(details.values()) == usage.input_tokens + usage.output_tokens


@pytest.mark.parametrize("concurrency", [1, 4])
def test_eval_traces_carry_run_and_item_ids(
    glossary_terms: list[GlossaryTerm], concurrency: int
) -> None:
    client = FakeLangfuseClient()
    pipeline = _pipeline(glossary_terms, client)
    items = load_dataset(SMOKE)
    variants = [Mode.PLAIN, Mode.GLOSSARY]
    run_eval(
        items,
        variants,
        pipeline.translate,
        glossary_terms,
        concurrency=concurrency,
        tracer=pipeline.tracer,
        run_id="20261108T120000Z",
    )
    traces = client.traces()
    assert len(traces) == len(items) * len(variants)
    attributes = [t.kwargs["trace_attributes"] for t in traces]
    assert {a["session_id"] for a in attributes} == {"20261108T120000Z"}
    assert all(a["tags"] == ["eval"] for a in attributes)
    tagged = {(a["metadata"]["item_id"], a["metadata"]["variant"]) for a in attributes}
    assert tagged == {(i.id, v.value) for i in items for v in variants}
    # Concurrent items never nest under each other's trace.
    for trace in traces:
        assert [o.name for o in client.children(trace)][-1] == "post_check"


# PAR-167: the refine feature's critique and refine calls are generations of their own.


def _refine_trace(**options: Any) -> tuple[FakeLangfuseClient, TranslationResult]:
    client = FakeLangfuseClient()
    pipeline = refine_pipeline(
        tracer=LangfuseTracer(client, client.propagate_attributes), **options
    )
    return client, pipeline.translate(refine_request(["glossary", "refine"]))


def test_refine_adds_critique_and_refine_generations_under_the_translation() -> None:
    client, _ = _refine_trace()
    [trace] = client.traces()
    names = [o.name for o in client.children(trace)]
    # the draft's stages (glossary mode: no memory lookup), then the second pass and re-check
    assert names[-5:] == ["model_call", "post_check", "critique", "refine", "post_check"]
    [critique] = [o for o in client.observations if o.name == "critique"]
    [refine] = [o for o in client.observations if o.name == "refine"]
    for observation, model, usage in (
        (critique, "fake/critic", CRITIC_USAGE),
        (refine, "fake/echo", REFINE_USAGE),
    ):
        assert observation.kwargs["as_type"] == "generation"
        assert {
            "model": model,
            "usage_details": usage_details(usage),
            "cost_details": {"total": usage.cost_usd},
        } in observation.updates
    critique_metadata = _metadata(critique)
    assert critique_metadata["segments"] == 2
    assert critique_metadata["parsed"] is True
    assert critique_metadata["annotations"] == 1
    assert critique_metadata["annotations_by_category"] == {"terminology": 1}
    assert critique_metadata["annotations_by_severity"] == {"major": 1}
    assert critique_metadata["segments_flagged"] == 1
    refine_metadata = _metadata(refine)
    assert refine_metadata["segments"] == 1
    assert refine_metadata["segments_changed"] == 1


def test_a_clean_critique_traces_no_refine_call() -> None:
    clean = ScriptedChatModel(
        lambda _: '{"segments": [{"n": 1, "errors": []}, {"n": 2, "errors": []}]}',
        name="fake/critic",
    )
    client, result = _refine_trace(critic=clean)
    names = [o.name for o in client.observations]
    assert "critique" in names
    assert "refine" not in names
    assert result.refine is not None
    assert result.refine.refined == 0


def test_a_failed_critique_is_a_span_with_the_error_type_only() -> None:
    client, _ = _refine_trace(critic=BrokenCritic())
    [critique] = [o for o in client.observations if o.name == "critique"]
    assert _metadata(critique)["error"] == "RuntimeError"
    assert "refine" not in [o.name for o in client.observations]
    assert "provider said no" not in repr([(o.kwargs, o.updates) for o in client.observations])


class BrokenCritic(ScriptedChatModel):
    def __init__(self) -> None:
        super().__init__(lambda _: "", name="fake/critic")

    def complete(self, system: str, user: str) -> ChatCompletion:
        raise RuntimeError("provider said no")
