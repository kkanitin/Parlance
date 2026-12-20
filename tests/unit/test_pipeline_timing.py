"""Stage timings and model calls on every translation (PAR-229)."""

import time
from pathlib import Path

from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, Mode, TranslationRequest
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import TranslationPipeline
from parlance.pipeline.timing import STAGE_OF_SPAN, StageClock, clocked, timed
from parlance.quality.llm_judge import LLMJudgeEstimator
from parlance.refine.critic import MqmCritic
from parlance.refine.refiner import Refiner
from parlance.tracing import RecordingTracer
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from parlance.translators.base import ChatCompletion
from tests.fakes import FakeChatModel, FakeJudgeChatModel, ScriptedChatModel

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"
TERM = GlossaryTerm(
    term_id="premium",
    source_lang="en",
    target_lang="th",
    domain="insurance",
    source_term="premium",
    target_term="เบี้ยประกันภัย",
)
SLOW_SECONDS = 0.05


class SlowChatModel(FakeChatModel):
    """Takes ``SLOW_SECONDS`` per call, so the model call dominates the total."""

    def complete(self, system: str, user: str) -> ChatCompletion:
        time.sleep(SLOW_SECONDS)
        return super().complete(system, user)


def _pipeline(chat: FakeChatModel, **options: object) -> TranslationPipeline:
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository([TERM, *reverse_terms([TERM])]),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=chat,
        **options,  # type: ignore[arg-type]
    )


def _request(features: list[str] | None = None) -> TranslationRequest:
    return TranslationRequest(
        text="Pay the premium. Read your policy.",
        source_lang="en",
        target_lang="th",
        mode=Mode.GLOSSARY,
        features=features,
    )


def test_a_translation_records_its_stages_total_and_one_model_call() -> None:
    result = _pipeline(SlowChatModel()).translate(_request())

    timings = result.timings
    assert timings is not None
    assert set(timings.stages_ms) == {"retrieve", "translate", "check"}
    assert timings.model_calls == 1
    assert timings.stages_ms["translate"] >= SLOW_SECONDS * 1000
    # The stages cover the call: what is in no stage is small next to a model call.
    assert sum(timings.stages_ms.values()) <= timings.total_ms
    assert sum(timings.stages_ms.values()) >= 0.95 * timings.total_ms


def test_timings_do_not_depend_on_the_tracer() -> None:
    tracer = RecordingTracer()
    result = _pipeline(FakeChatModel(), tracer=tracer).translate(_request())

    assert result.timings is not None
    assert set(result.timings.stages_ms) == {"retrieve", "translate", "check"}
    assert "model_call" in tracer.spans


def test_refine_and_quality_estimate_add_their_stages_and_calls() -> None:
    critic = ScriptedChatModel(
        '{"segments": [{"n": 1, "errors": []}, {"n": 2, "errors": []}]}', name="fake/critic"
    )
    pipeline = _pipeline(
        FakeChatModel(),
        critic=MqmCritic(critic, PROMPTS_DIR),
        refiner=Refiner(PROMPTS_DIR),
        quality_estimator=LLMJudgeEstimator(FakeJudgeChatModel(), PROMPTS_DIR),
    )

    result = pipeline.translate(_request(["glossary", "refine"]))

    assert result.timings is not None
    # The critic flagged nothing, so the refiner made no call and has no stage.
    assert set(result.timings.stages_ms) == {
        "retrieve",
        "translate",
        "critique",
        "quality",
        "check",
    }
    assert result.timings.model_calls == 3  # draft, critique, quality estimate


def test_prepare_alone_records_nothing_and_needs_no_clock() -> None:
    prepared = _pipeline(FakeChatModel()).prepare(_request())

    assert prepared.prompt is not None


def test_every_stage_span_maps_to_a_stage() -> None:
    assert set(STAGE_OF_SPAN.values()) == {
        "retrieve",
        "translate",
        "critique",
        "refine",
        "naturalize",
        "quality",
        "check",
    }


def test_the_clock_adds_repeated_stages_and_counts_only_model_calls() -> None:
    with clocked() as clock:
        with timed("post_check", model_call=False):
            pass
        with timed("post_check", model_call=False):
            pass
        with timed("model_call", model_call=True):
            pass
    timings = clock.timings()

    assert set(timings.stages_ms) == {"check", "translate"}
    assert timings.model_calls == 1


def test_timing_outside_a_clock_is_ignored() -> None:
    with timed("post_check", model_call=True):
        pass  # no running clock: nothing to add to, and no error

    assert StageClock().timings().model_calls == 0
