from collections.abc import Sequence
from pathlib import Path

import pytest

from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, LangPair, Mode, TranslationMemoryMatch, TranslationRequest
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import NUMBERING_WARNING, PipelineConfigError, TranslationPipeline
from parlance.tracing import RecordingTracer
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from tests.fakes import FakeChatModel, FakeSegmentTranslator

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"


class OneMatchMemory:
    def search(self, pair, domain, text, limit, *, exclude=()):  # type: ignore[no-untyped-def]
        return [TranslationMemoryMatch(source_text="Hello.", target_text="สวัสดี", score=0.8)]


class RecordingMemory:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def search(
        self, pair: LangPair, domain: str, text: str, limit: int, *, exclude: Sequence[str] = ()
    ) -> list[TranslationMemoryMatch]:
        self.queries.append(text)
        return []

    def snapshot(self) -> dict[str, object]:
        return {}


@pytest.mark.parametrize("mode", [Mode.PLAIN, Mode.GLOSSARY, Mode.GOOGLE])
def test_modes_without_memory_feature_never_query_it(
    glossary_terms: list[GlossaryTerm], mode: Mode
) -> None:
    memory = RecordingMemory()
    pipeline = _pipeline(
        glossary_terms, memory=memory, machine_translators={"google": FakeSegmentTranslator()}
    )
    pipeline.translate(_request("Read your policy.", mode))
    assert memory.queries == []


def test_full_mode_queries_memory_unless_limit_is_zero(glossary_terms: list[GlossaryTerm]) -> None:
    memory = RecordingMemory()
    _pipeline(glossary_terms, memory=memory).translate(_request("Read your policy.", Mode.FULL))
    assert memory.queries == ["Read your policy."]
    off = RecordingMemory()
    _pipeline(glossary_terms, memory=off, memory_limit=0).translate(
        _request("Read your policy.", Mode.FULL)
    )
    assert off.queries == []


def _pipeline(
    terms: list[GlossaryTerm], chat: FakeChatModel | None = None, **kwargs: object
) -> TranslationPipeline:
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository(terms + reverse_terms(terms)),
        memory=kwargs.pop("memory", EmptyTranslationMemoryRepository()),  # type: ignore[arg-type]
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=chat or FakeChatModel(),
        **kwargs,  # type: ignore[arg-type]
    )


def _request(text: str, mode: Mode, **kwargs: object) -> TranslationRequest:
    return TranslationRequest(text=text, source_lang="en", target_lang="th", mode=mode, **kwargs)


def test_glossary_mode_injects_terms_and_checks_them(glossary_terms: list[GlossaryTerm]) -> None:
    chat = FakeChatModel(reply=lambda _: "ผู้เอาประกันภัยต้องชำระเงิน")
    result = _pipeline(glossary_terms, chat).translate(
        _request("The insured must pay the premium.", Mode.GLOSSARY)
    )
    _, user = chat.prompts[0]
    assert "- insured → ผู้เอาประกันภัย" in user
    assert result.terms.hit == ["ins-001"]
    assert result.terms.missed == ["ins-005"]
    assert result.lang_pair == "en-GB->th-TH"
    assert result.prompt_version is not None
    assert result.prompt_version.startswith("translate.v1@")
    assert result.usage.cost_usd == 0.001


def test_plain_mode_omits_glossary_but_still_checks_terms(
    glossary_terms: list[GlossaryTerm],
) -> None:
    chat = FakeChatModel(reply=lambda _: "นโยบาย")
    result = _pipeline(glossary_terms, chat).translate(_request("Read your policy.", Mode.PLAIN))
    assert "terminology" not in chat.prompts[0][1]
    assert result.terms.missed == ["ins-004"]
    assert result.terms.forbidden_used == ["ins-004"]


def test_full_mode_adds_register_context_domain_and_memory(
    glossary_terms: list[GlossaryTerm],
) -> None:
    chat = FakeChatModel()
    _pipeline(glossary_terms, chat, memory=OneMatchMemory()).translate(
        _request(
            "Thank you.",
            Mode.FULL,
            register="polite_spoken_female",
            context_before="Dear customer,",
        )
    )
    user = chat.prompts[0][1]
    assert "Domain: insurance" in user
    assert "ค่ะ" in user
    assert "Dear customer," in user
    assert "สวัสดี" in user


def test_paragraphs_are_preserved(glossary_terms: list[GlossaryTerm]) -> None:
    result = _pipeline(glossary_terms).translate(
        _request("First one. Second one.\n\nNew paragraph.", Mode.PLAIN)
    )
    assert result.text == "FIRST ONE. SECOND ONE.\n\nNEW PARAGRAPH."
    assert result.segments == 3


def test_lost_numbering_falls_back_with_warning(glossary_terms: list[GlossaryTerm]) -> None:
    chat = FakeChatModel(keep_numbers=False)
    result = _pipeline(glossary_terms, chat).translate(_request("One. Two.", Mode.PLAIN))
    assert result.text == "ONE. TWO."
    assert result.warnings == [NUMBERING_WARNING]


def test_google_mode_uses_machine_translator_without_prompt(
    glossary_terms: list[GlossaryTerm],
) -> None:
    chat = FakeChatModel()
    pipeline = _pipeline(
        glossary_terms, chat, machine_translators={"google": FakeSegmentTranslator()}
    )
    result = pipeline.translate(_request("abc.", Mode.GOOGLE))
    assert result.text == ".cba"
    assert result.prompt_version is None
    assert chat.prompts == []


def test_google_mode_without_translator_fails_clearly(glossary_terms: list[GlossaryTerm]) -> None:
    with pytest.raises(PipelineConfigError):
        _pipeline(glossary_terms).translate(_request("abc.", Mode.GOOGLE))


def test_thai_to_english_direction(glossary_terms: list[GlossaryTerm]) -> None:
    chat = FakeChatModel(reply=lambda _: "The premium is due.")
    request = TranslationRequest(
        text="เบี้ยประกันภัยครบกำหนดชำระ", source_lang="th", target_lang="en", mode=Mode.GLOSSARY
    )
    result = _pipeline(glossary_terms, chat).translate(request)
    assert "- เบี้ยประกันภัย → premium" in chat.prompts[0][1]
    assert result.terms.hit == ["ins-005~rev"]


def test_stages_are_traced(glossary_terms: list[GlossaryTerm]) -> None:
    tracer = RecordingTracer()
    _pipeline(glossary_terms, tracer=tracer).translate(_request("Hi.", Mode.FULL))
    assert tracer.spans == [
        "translate",
        "segment",
        "glossary_lookup",
        "translation_memory_retrieval",
        "build_prompt",
        "model_call",
        "post_check",
    ]


def test_invalid_register_rejected_before_model_call(glossary_terms: list[GlossaryTerm]) -> None:
    chat = FakeChatModel()
    with pytest.raises(ValueError, match="Register"):
        _pipeline(glossary_terms, chat).translate(_request("Hi.", Mode.FULL, register="slang"))
    assert chat.prompts == []


def test_empty_input_rejected(glossary_terms: list[GlossaryTerm]) -> None:
    with pytest.raises(ValueError, match="Nothing to translate"):
        _pipeline(glossary_terms).translate(_request("   ", Mode.PLAIN))


@pytest.mark.parametrize(("domain", "insurance_wording"), [("insurance", True), ("cooking", False)])
def test_register_wording_follows_the_request_domain(
    glossary_terms: list[GlossaryTerm], domain: str, insurance_wording: bool
) -> None:
    chat = FakeChatModel()
    _pipeline(glossary_terms, chat).translate(_request("Hello.", Mode.FULL, domain=domain))
    _, user = chat.prompts[0]
    register = next(line for line in user.splitlines() if line.startswith("Register:"))
    assert ("insurance policy wording" in register) is insurance_wording
