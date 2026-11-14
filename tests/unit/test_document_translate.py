from pathlib import Path

import pytest

from parlance.documents.translate import translate_document
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, Mode, TranslationRequest
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import TranslationPipeline, UnknownModelError
from parlance.sources.base import Block, Document
from parlance.sources.docx_source import DocxSource
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from tests.fakes import FakeChatModel

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "documents"


def _pipeline(terms: list[GlossaryTerm], chat: FakeChatModel) -> TranslationPipeline:
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository(terms + reverse_terms(terms)),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=chat,
    )


def _request(source: str, target: str, mode: Mode = Mode.FULL) -> TranslationRequest:
    return TranslationRequest(text="", source_lang=source, target_lang=target, mode=mode)


def _tagged(text: str) -> str:
    return f"<{text}>"


def test_english_document_comes_back_translated_block_by_block_in_order(
    glossary_terms: list[GlossaryTerm],
) -> None:
    document = DocxSource(FIXTURES / "policy_en.docx").load()
    chat = FakeChatModel(reply=_tagged)

    result = translate_document(_pipeline(glossary_terms, chat), document, _request("en", "th"))

    assert [o.index for o in result.blocks] == list(range(len(document.blocks)))
    assert [o.block for o in result.blocks] == document.blocks
    by_text = {o.block.text: o for o in result.blocks}
    assert by_text["Part A General Conditions"].text == "<Part A General Conditions>"
    assert by_text["Part A General Conditions"].status == "translated"
    # Amounts have no letters: kept as they are, no model call.
    assert by_text["1,000,000"].status == "skipped"
    assert by_text["1,000,000"].text == "1,000,000"
    report = result.report
    assert (report.blocks, report.translated, report.failed, report.skipped) == (18, 16, 0, 2)
    assert len(chat.prompts) == 16
    assert report.mode == "full"
    assert report.model == "fake/echo"
    assert report.lang_pair == "en-GB->th-TH"
    assert report.prompt_version is not None
    assert report.segments == sum(o.segments for o in result.blocks)
    assert report.usage.input_tokens == 16 * 10
    assert report.usage.cost_usd == pytest.approx(16 * 0.001)
    # "insured" is in the glossary; the fake model never writes its Thai term.
    assert report.terms_missed > 0
    assert report.term_accuracy == 0.0
    assert report.memory_hit_rate == 0.0  # `full` uses memory; the memory is empty


def test_thai_document_translates_to_english(glossary_terms: list[GlossaryTerm]) -> None:
    document = DocxSource(FIXTURES / "policy_th.docx").load()

    result = translate_document(
        _pipeline(glossary_terms, FakeChatModel(reply=_tagged)), document, _request("th", "en")
    )

    assert result.report.lang_pair == "th-TH->en-GB"
    assert result.blocks[0].text == "<กรมธรรม์ประกันภัยรถยนต์ตัวอย่าง>"
    # Thai digits are not letters either.
    assert [o.status for o in result.blocks if o.block.text == "๑,๐๐๐,๐๐๐"] == ["skipped"]
    assert result.report.failed == 0
    assert result.report.translated == 16


def test_each_block_gets_its_heading_path_and_previous_block_as_context(
    glossary_terms: list[GlossaryTerm],
) -> None:
    document = Document(
        blocks=[
            Block(kind="heading", text="Exclusions", path=["Exclusions"]),
            Block(kind="clause", text="4.1 Wear and tear.", path=["Exclusions"]),
            Block(kind="clause", text="4.2 War.", path=["Exclusions"]),
        ]
    )
    chat = FakeChatModel(reply=_tagged)

    translate_document(_pipeline(glossary_terms, chat), document, _request("en", "th"))

    last_prompt = chat.prompts[-1][1]
    assert "Exclusions" in last_prompt
    assert "4.1 Wear and tear." in last_prompt
    # The heading's own block is not repeated as "previous block" context.
    second_prompt = chat.prompts[1][1]
    assert second_prompt.count("Exclusions") == 1


def test_a_failing_block_is_reported_and_kept_in_the_source_language(
    glossary_terms: list[GlossaryTerm],
) -> None:
    secret = "The insured lives at 12 Secret Road."

    def reply(text: str) -> str:
        if "Secret" in text:
            raise TimeoutError(f"provider timed out on: {text}")
        return _tagged(text)

    document = Document(
        blocks=[Block(text="First clause."), Block(text=secret), Block(text="Last clause.")]
    )

    result = translate_document(
        _pipeline(glossary_terms, FakeChatModel(reply=reply)), document, _request("en", "th")
    )

    assert [(o.status, o.text) for o in result.blocks] == [
        ("translated", "<First clause.>"),
        ("failed", secret),
        ("translated", "<Last clause.>"),
    ]
    assert result.blocks[1].error == "TimeoutError"
    report = result.report
    assert (report.translated, report.failed, report.segments_failed) == (2, 1, 1)
    assert [(f.index, f.kind, f.error) for f in report.failed_blocks] == [
        (1, "paragraph", "TimeoutError")
    ]
    # The report never carries customer text, not even inside an error message.
    assert "Secret" not in report.model_dump_json()


def test_request_errors_fail_the_whole_document_before_any_model_call(
    glossary_terms: list[GlossaryTerm],
) -> None:
    chat = FakeChatModel()
    request = _request("en", "th").model_copy(update={"model": "not/configured"})

    with pytest.raises(UnknownModelError):
        translate_document(
            _pipeline(glossary_terms, chat), Document(blocks=[Block(text="Hi.")]), request
        )
    with pytest.raises(ValueError, match="No profile"):
        translate_document(
            _pipeline(glossary_terms, chat),
            Document(blocks=[Block(text="Hi.")]),
            _request("en", "xx"),
        )
    assert chat.prompts == []


def test_concurrency_gives_the_same_outcomes_in_block_order(
    glossary_terms: list[GlossaryTerm],
) -> None:
    document = DocxSource(FIXTURES / "policy_en.docx").load()
    serial = translate_document(
        _pipeline(glossary_terms, FakeChatModel(reply=_tagged)), document, _request("en", "th")
    )
    seen: list[int] = []

    parallel = translate_document(
        _pipeline(glossary_terms, FakeChatModel(reply=_tagged)),
        document,
        _request("en", "th"),
        concurrency=4,
        on_block=lambda outcome: seen.append(outcome.index),
    )

    assert parallel.blocks == serial.blocks
    assert parallel.report == serial.report
    assert seen == list(range(len(document.blocks)))


def test_split_blocks_and_short_segments_are_counted(glossary_terms: list[GlossaryTerm]) -> None:
    document = Document(
        blocks=[Block(text="Yes. The insurer pays within fifteen days."), Block(text="One.")]
    )

    result = translate_document(
        _pipeline(glossary_terms, FakeChatModel(reply=_tagged)), document, _request("en", "th")
    )

    assert [(o.segments, o.short_segments) for o in result.blocks] == [(2, 1), (1, 0)]
    assert (result.report.blocks_split, result.report.short_segments) == (1, 1)


def test_memory_hit_rate_is_none_without_translation_memory(
    glossary_terms: list[GlossaryTerm],
) -> None:
    result = translate_document(
        _pipeline(glossary_terms, FakeChatModel(reply=_tagged)),
        Document(blocks=[Block(text="Hello.")]),
        _request("en", "th", Mode.GLOSSARY),
    )
    assert result.report.memory_hit_rate is None
    assert result.report.mode == "glossary"


def test_an_error_stops_queued_blocks_instead_of_translating_them(
    glossary_terms: list[GlossaryTerm],
) -> None:
    document = Document(blocks=[Block(text=f"Clause number {n}.") for n in range(40)])
    chat = FakeChatModel(reply=_tagged)

    def stop(_outcome: object) -> None:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        translate_document(
            _pipeline(glossary_terms, chat),
            document,
            _request("en", "th"),
            concurrency=2,
            on_block=stop,
        )
    assert len(chat.prompts) < 40
