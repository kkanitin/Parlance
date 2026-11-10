"""Per-segment risk signals (PAR-64): no extra model call, document result unchanged."""

from collections.abc import Sequence
from pathlib import Path

from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import (
    GlossaryTerm,
    LangPair,
    Mode,
    TermReport,
    TranslationMemoryMatch,
    TranslationRequest,
    TranslationResult,
    Usage,
)
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import NUMBERING_WARNING, TranslationPipeline
from parlance.pipeline.segment_signals import TRANSCRIPTION_WARNING_PREFIX
from parlance.sources.audio import WARNING_KEY
from parlance.sources.base import Block, Document
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from tests.fakes import FakeChatModel, FakeSegmentTranslator

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"

# "Read your policy." -> correct; "Pay the premium." -> a forbidden variant;
# "The insured signs." -> the term is missing.
REPLIES = {
    "Read your policy.": "อ่านกรมธรรม์ของคุณ",
    "Pay the premium.": "ชำระค่าพรีเมียม",
    "The insured signs.": "ผู้ลงนาม",
    "Thank you.": "ขอบคุณ",
}


class ScoredMemory:
    """Returns a strong match for one segment and nothing for the others."""

    def __init__(self) -> None:
        self.queries: list[str] = []

    def search(
        self, pair: LangPair, domain: str, text: str, limit: int, *, exclude: Sequence[str] = ()
    ) -> list[TranslationMemoryMatch]:
        self.queries.append(text)
        if text == "Read your policy.":
            return [
                TranslationMemoryMatch(source_text="Read the policy.", target_text="x", score=0.93),
                TranslationMemoryMatch(source_text="Read it.", target_text="y", score=0.61),
            ]
        return []

    def snapshot(self) -> dict[str, object]:
        return {}


def _pipeline(
    terms: list[GlossaryTerm], chat: FakeChatModel | None = None, **kwargs: object
) -> TranslationPipeline:
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository(terms + reverse_terms(terms)),
        memory=kwargs.pop("memory", EmptyTranslationMemoryRepository()),  # type: ignore[arg-type]
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=chat or FakeChatModel(reply=lambda text: REPLIES.get(text, text)),
        **kwargs,  # type: ignore[arg-type]
    )


def _translate(
    terms: list[GlossaryTerm],
    text: str,
    mode: Mode,
    chat: FakeChatModel | None = None,
    **kwargs: object,
) -> TranslationResult:
    request = TranslationRequest(text=text, source_lang="en", target_lang="th", mode=mode)
    return _pipeline(terms, chat, **kwargs).translate(request)


TEXT = "Read your policy. Pay the premium. The insured signs. Thank you."


def test_each_segment_gets_its_own_term_check(glossary_terms: list[GlossaryTerm]) -> None:
    result = _translate(glossary_terms, TEXT, Mode.GLOSSARY)
    policy, premium, insured, thanks = result.segment_signals
    assert [s.source for s in result.segment_signals] == [
        "Read your policy.",
        "Pay the premium.",
        "The insured signs.",
        "Thank you.",
    ]
    assert policy.translation == "อ่านกรมธรรม์ของคุณ"
    assert policy.terms is not None and policy.terms.hit == ["ins-004"]
    assert premium.terms is not None
    assert premium.terms.missed == ["ins-005"] and premium.terms.forbidden_used == ["ins-005"]
    assert insured.terms is not None and insured.terms.missed == ["ins-001"]
    assert thanks.terms is not None and thanks.terms.hit == thanks.terms.missed == []
    assert all(s.warnings == [] for s in result.segment_signals)


def test_document_level_terms_are_unchanged(glossary_terms: list[GlossaryTerm]) -> None:
    result = _translate(glossary_terms, TEXT, Mode.GLOSSARY)
    assert result.terms.hit == ["ins-004"]
    assert result.terms.missed == ["ins-005", "ins-001"]
    assert result.terms.forbidden_used == ["ins-005"]
    assert [t.term_id for t in result.matched_terms] == ["ins-004", "ins-005", "ins-001"]


def test_memory_signal_per_segment_in_full_mode(glossary_terms: list[GlossaryTerm]) -> None:
    memory = ScoredMemory()
    result = _translate(glossary_terms, TEXT, Mode.FULL, memory=memory)
    first, second, *_ = result.segment_signals
    assert (first.memory_best_score, first.memory_matches) == (0.93, 2)
    assert (second.memory_best_score, second.memory_matches) == (0.0, 0)
    # The prompt still gets the deduplicated top examples, searched once per segment.
    assert [m.score for m in result.memory] == [0.93, 0.61]
    assert memory.queries == [s.source for s in result.segment_signals]


def test_memory_signal_is_none_without_the_memory_feature(
    glossary_terms: list[GlossaryTerm],
) -> None:
    memory = ScoredMemory()
    result = _translate(glossary_terms, TEXT, Mode.GLOSSARY, memory=memory)
    assert memory.queries == []
    assert all(
        s.memory_best_score is None and s.memory_matches is None for s in result.segment_signals
    )


def test_broken_numbering_flags_every_segment_without_a_term_check(
    glossary_terms: list[GlossaryTerm],
) -> None:
    chat = FakeChatModel(reply=lambda text: REPLIES.get(text, text), keep_numbers=False)
    result = _translate(glossary_terms, TEXT, Mode.GLOSSARY, chat=chat)
    assert NUMBERING_WARNING in result.warnings
    assert len(result.segment_signals) == 4
    for signal in result.segment_signals:
        assert signal.translation is None and signal.terms is None
        assert signal.warnings == [NUMBERING_WARNING]


def test_machine_translation_has_segment_signals(glossary_terms: list[GlossaryTerm]) -> None:
    result = _translate(
        glossary_terms, TEXT, Mode.GOOGLE, machine_translator=FakeSegmentTranslator()
    )
    assert [s.translation for s in result.segment_signals] == [
        s.source[::-1] for s in result.segment_signals
    ]
    assert result.segment_signals[0].terms is not None


def test_transcription_warning_reaches_its_segment(glossary_terms: list[GlossaryTerm]) -> None:
    class Captions:
        def load(self) -> Document:
            return Document(
                blocks=[
                    Block(kind="caption", text="Thank you."),
                    Block(kind="caption", text="Thank you.", metadata={WARNING_KEY: "repeated"}),
                ]
            )

    request = TranslationRequest(text="", source_lang="en", target_lang="th", mode=Mode.PLAIN)
    result = _pipeline(glossary_terms).translate(request, Captions())
    assert [s.warnings for s in result.segment_signals] == [
        [],
        [TRANSCRIPTION_WARNING_PREFIX + "repeated"],
    ]


def test_prompt_is_unchanged_by_signal_collection(glossary_terms: list[GlossaryTerm]) -> None:
    chat = FakeChatModel(reply=lambda text: REPLIES.get(text, text))
    pipeline = _pipeline(glossary_terms, chat, memory=ScoredMemory())
    request = TranslationRequest(text=TEXT, source_lang="en", target_lang="th", mode=Mode.FULL)
    prepared = pipeline.prepare(request)
    pipeline.translate(request)
    assert prepared.prompt is not None
    assert chat.prompts == [(prepared.prompt.system, prepared.prompt.user)]
    assert [m.score for m in prepared.memory] == [0.93, 0.61]


def test_results_without_signals_still_load() -> None:
    old = TranslationResult(
        text="x",
        mode="glossary",
        lang_pair="en-GB->th-TH",
        domain="insurance",
        register_id=None,
        model="m",
        prompt_version=None,
        latency_ms=1,
        usage=Usage(),
        segments=1,
        terms=TermReport(),
    ).model_dump(mode="json")
    old.pop("segment_signals")
    assert TranslationResult.model_validate(old).segment_signals == []


def test_cli_lists_segments_with_signals(glossary_terms: list[GlossaryTerm]) -> None:
    from parlance.cli import _segment_signal_lines  # noqa: PLC0415

    assert _segment_signal_lines(_translate(glossary_terms, TEXT, Mode.GLOSSARY)) == [
        "segment 2: missed ins-005; forbidden variant for ins-005",
        "segment 3: missed ins-001",
    ]
    chat = FakeChatModel(keep_numbers=False)
    broken = _translate(glossary_terms, TEXT, Mode.GLOSSARY, chat=chat)
    assert _segment_signal_lines(broken) == []  # already printed once as a document warning
