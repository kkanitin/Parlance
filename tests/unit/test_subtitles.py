"""Subtitles (PAR-91): translation by cue window, SRT/VTT, line wrapping. Offline."""

import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parlance import cli
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, Mode, TranslationRequest
from parlance.pipeline import stages
from parlance.pipeline.runner import TranslationPipeline
from parlance.profiles import get_profile
from parlance.prompt_template import PromptBuilder
from parlance.sources import segmentation
from parlance.sources.audio import (
    END_KEY,
    REPEATED_TEXT_WARNING,
    START_KEY,
    WARNING_KEY,
    AudioSource,
    TranscriptSegment,
)
from parlance.sources.base import Block, Document
from parlance.subtitles import cli as subtitles_cli
from parlance.subtitles.formats import (
    TOO_MANY_LINES_WARNING,
    SubtitleCue,
    parse_seconds,
    parse_subtitles,
    to_srt,
    to_transcript,
    to_vtt,
    visible_width,
    wrap_lines,
)
from parlance.subtitles.translate import translate_captions
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from tests.fakes import FakeChatModel, FakeTranscriber

# Both methods are off by default (PAR-246).
pytestmark = pytest.mark.usefixtures("translation_methods_on")

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "audio" / "two_utterances.wav"
EN = get_profile("en")
TH = get_profile("th")


def _pipeline(chat: object = None, terms: list[GlossaryTerm] | None = None) -> TranslationPipeline:
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository((terms or []) + reverse_terms(terms or [])),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(ROOT / "src" / "parlance" / "prompts"),
        chat_model=chat or FakeChatModel(),  # type: ignore[arg-type]
    )


def _request(mode: Mode = Mode.GLOSSARY) -> TranslationRequest:
    return TranslationRequest(text="", source_lang="en", target_lang="th", mode=mode)


def _captions(texts: list[str], step: float = 1.5) -> Document:
    blocks = [
        Block(
            kind="caption",
            text=text,
            metadata={START_KEY: f"{i * step:.3f}", END_KEY: f"{i * step + 1.25:.3f}"},
        )
        for i, text in enumerate(texts)
    ]
    return Document(blocks=blocks)


# --- acceptance: fake-transcribed fixture -> valid SRT and VTT, same cues and times ---


def test_fake_transcribed_fixture_gives_srt_and_vtt_with_source_cues_and_times() -> None:
    segments = [
        TranscriptSegment(0.25, 1.25, "The insured must pay the premium."),
        TranscriptSegment(1.75, 2.75, "Claims & <notes> are due in 30 days."),
    ]
    document = AudioSource(FIXTURE, EN, FakeTranscriber(segments)).load()

    translated = translate_captions(_pipeline(), document, _request())

    expected_times = [(250, 1250), (1750, 2750)]
    for render in (to_srt, to_vtt):
        cues = parse_subtitles(render(translated.cues, TH))
        assert [(start, end) for start, end, _ in cues] == expected_times
        assert len(cues) == len(document.blocks)
    srt = to_srt(translated.cues, TH)
    assert srt.startswith("1\n00:00:00,250 --> 00:00:01,250\nTHE INSURED MUST PAY THE PREMIUM.\n")
    vtt = to_vtt(translated.cues, TH)
    assert vtt.startswith("WEBVTT\n\n00:00:00.250 --> 00:00:01.250\n")
    assert "CLAIMS &amp; &lt;NOTES&gt;\nARE DUE IN 30 DAYS.\n" in vtt  # wrapped at 35


# --- translation by window ---


def test_windows_split_back_to_one_text_per_cue() -> None:
    texts = [f"Sentence {n} here. And a second one {n}." for n in range(10)]
    chat = FakeChatModel()

    translated = translate_captions(_pipeline(chat), _captions(texts), _request(), window=4)

    assert len(chat.prompts) == 3  # 4 + 4 + 2 cues
    assert [cue.text for cue in translated.cues] == [t.upper() for t in texts]
    assert [cue.source_text for cue in translated.cues] == texts
    assert all(cue.warnings == () for cue in translated.cues)


def test_assemble_keeps_one_chunk_per_block() -> None:
    """translate_captions relies on this: if assemble changes, subtitles misalign."""
    document = _captions(["One. Two.", "Three.", "Four. Five. Six."])
    segments = segmentation.segment(document, EN)
    text = stages.assemble(segments, [s.text for s in segments], EN)
    assert text.split(stages.PARAGRAPH_SEPARATOR) == ["One. Two.", "Three.", "Four. Five. Six."]


def test_broken_numbering_falls_back_to_one_cue_per_call() -> None:
    texts = ["First cue.", "Second cue.", "Third cue."]
    chat = FakeChatModel(keep_numbers=False)

    translated = translate_captions(_pipeline(chat), _captions(texts), _request(), window=3)

    assert len(chat.prompts) == 1 + 3  # the window, then each cue alone
    assert [cue.text for cue in translated.cues] == ["FIRST CUE.", "SECOND CUE.", "THIRD CUE."]
    assert [(c.start_ms, c.end_ms) for c in translated.cues] == [
        (0, 1250),
        (1500, 2750),
        (3000, 4250),
    ]


class _FailingChat:
    name = "fake/failing"

    def complete(self, system: str, user: str) -> object:
        raise TimeoutError("provider timed out")


def test_failed_model_call_keeps_source_text_and_times() -> None:
    texts = ["First cue.", "Second cue."]
    translated = translate_captions(_pipeline(_FailingChat()), _captions(texts), _request())

    assert [cue.text for cue in translated.cues] == texts
    assert all("not translated (TimeoutError)" in cue.warnings[0] for cue in translated.cues)
    assert translated.untranslated == 2
    assert [(c.start_ms, c.end_ms) for c in translated.cues] == [(0, 1250), (1500, 2750)]


def test_full_mode_passes_previous_cues_as_context() -> None:
    texts = ["Alpha cue.", "Bravo cue.", "Charlie cue.", "Delta cue."]
    chat = FakeChatModel()

    translate_captions(_pipeline(chat), _captions(texts), _request(Mode.FULL), window=2)

    _, second_user = chat.prompts[1]
    system, _ = chat.prompts[1]
    prompt = system + second_user
    assert "Alpha cue." in prompt
    assert "Bravo cue." in prompt
    assert "[1] Charlie cue." in second_user


def test_glossary_terms_are_checked_per_window() -> None:
    term = GlossaryTerm(
        term_id="ins-001",
        source_lang="en",
        target_lang="th",
        source_term="premium",
        target_term="เบี้ยประกันภัย",
        domain="insurance",
    )
    translated = translate_captions(
        _pipeline(terms=[term]), _captions(["Pay the premium."]), _request()
    )
    assert [t.term_id for t in translated.results[0].matched_terms] == ["ins-001"]


def test_transcription_warning_reaches_cue_and_transcript() -> None:
    document = _captions(["Again again again."])
    document.blocks[0].metadata[WARNING_KEY] = REPEATED_TEXT_WARNING

    translated = translate_captions(_pipeline(), document, _request())

    assert translated.cues[0].warnings == (REPEATED_TEXT_WARNING,)
    transcript = to_transcript(translated.cues, EN, TH)
    assert f"!  {REPEATED_TEXT_WARNING}" in transcript
    assert "en: Again again again." in transcript
    assert "th: AGAIN AGAIN AGAIN." in transcript


def test_block_without_times_is_refused() -> None:
    with pytest.raises(ValueError, match="Block 1 has no start/end time"):
        translate_captions(_pipeline(), Document(blocks=[Block(text="x")]), _request())


# --- formats ---


def test_times_are_exact_milliseconds_including_hours() -> None:
    assert parse_seconds("3725.004") == 3_725_004
    assert parse_seconds("0.1") == 100
    cue = SubtitleCue(3_725_004, 3_726_999, "src", "text")
    assert "01:02:05,004 --> 01:02:06,999" in to_srt([cue], EN)
    assert "01:02:05.004 --> 01:02:06.999" in to_vtt([cue], EN)


def test_empty_translation_shows_the_source_never_an_empty_cue() -> None:
    cue = SubtitleCue(0, 1000, "Source words.", "")
    assert parse_subtitles(to_srt([cue], EN)) == [(0, 1000, "Source words.")]


def test_parse_subtitles_round_trips_multi_line_cues() -> None:
    cues = [
        SubtitleCue(0, 2000, "s", "The insured must notify the insurer of every claim quickly."),
        SubtitleCue(2500, 4000, "s", "Short."),
    ]
    parsed = parse_subtitles(to_vtt(cues, EN))
    assert [p[2] for p in parsed] == [
        "The insured must notify the\ninsurer of every claim quickly.",
        "Short.",
    ]


# --- line wrapping ---


def test_english_wraps_into_two_balanced_lines_within_the_limit() -> None:
    text = "The insured must notify the insurer of every claim within thirty days."
    lines = wrap_lines(text, EN)
    assert len(lines) == 2
    assert all(visible_width(line) <= EN.subtitle_line_length for line in lines)
    assert " ".join(lines) == text


def test_english_never_breaks_before_punctuation_or_after_an_opening_bracket() -> None:
    text = "Cover applies to accidents ( see clause 4 ) , not to illness or wear and tear."
    lines = wrap_lines(text, EN)
    assert all(not line.startswith((")", ",", ".")) for line in lines)
    assert all(not line.endswith("(") for line in lines)


def test_overlong_word_stays_whole() -> None:
    word = "x" * 60
    assert wrap_lines(f"{word} end", EN) == [word, "end"]


def test_thai_width_ignores_vowel_and_tone_marks() -> None:
    text = "ผู้ที่ได้รับผลประโยชน์ตามกรมธรรม์นี้ต้องแจ้ง"
    assert len(text) > TH.subtitle_line_length >= visible_width(text)
    assert wrap_lines(text, TH) == [text]


def test_thai_wraps_at_word_boundaries_within_the_limit() -> None:
    text = "ผู้เอาประกันภัยต้องแจ้งการเรียกร้องค่าสินไหมทดแทนภายในสามสิบวันนับแต่วันที่เกิดเหตุ"
    lines = wrap_lines(text, TH)
    assert len(lines) > 1
    assert "".join(lines) == text  # cut at offsets, nothing added or lost
    assert all(visible_width(line) <= TH.subtitle_line_length for line in lines)
    cuts = [len("".join(lines[: i + 1])) for i in range(len(lines) - 1)]
    assert set(cuts) <= set(TH.line_breaks(text))  # only at word boundaries


def test_too_many_lines_is_flagged_in_the_transcript() -> None:
    cue = SubtitleCue(0, 1000, "s", "word " * 30)
    assert TOO_MANY_LINES_WARNING in to_transcript([cue], EN, EN)


# --- CLI ---


def test_translate_media_writes_subtitles_and_transcript(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    segments = [
        TranscriptSegment(0.25, 1.25, "Hello there."),
        TranscriptSegment(1.75, 2.75, "Bye."),
    ]
    monkeypatch.setattr(
        subtitles_cli, "build_transcriber", lambda _settings: FakeTranscriber(segments)
    )
    monkeypatch.setattr(subtitles_cli, "build_or_exit", lambda *_args, **_kwargs: _pipeline())

    args = ["translate-media", str(FIXTURE), "--from", "en", "--to", "th", "--format", "both"]
    result = CliRunner().invoke(cli.app, [*args, "--output-dir", str(tmp_path)])

    assert result.exit_code == 0, result.output
    srt = (tmp_path / "two_utterances.th.srt").read_text(encoding="utf-8")
    vtt = (tmp_path / "two_utterances.th.vtt").read_text(encoding="utf-8")
    transcript = (tmp_path / "two_utterances.th.transcript.txt").read_text(encoding="utf-8")
    assert [c[:2] for c in parse_subtitles(srt)] == [(250, 1250), (1750, 2750)]
    assert [c[2] for c in parse_subtitles(vtt)] == ["HELLO THERE.", "BYE."]
    assert "en: Hello there." in transcript


def test_translate_media_needs_the_spoken_language(tmp_path: Path) -> None:
    result = CliRunner().invoke(cli.app, ["translate-media", str(FIXTURE), "--to", "th"])
    assert result.exit_code == 2
    # Typer forces coloured output when GITHUB_ACTIONS is set, which splits "--from".
    assert "--from" in re.sub(r"\x1b\[[0-9;]*m", "", result.output)
