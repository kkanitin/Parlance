"""Speech eval (PAR-92): offline, with a fake transcriber and fake chat model."""

import hashlib
import json
from pathlib import Path

import pytest

from parlance.eval import speech_sample
from parlance.eval.speech import (
    ErrorCounts,
    SpeechItem,
    SpeechSampleError,
    evaluate_item,
    load_speech_sample,
    summarize,
    summary_table,
    transcription_errors,
    write_speech_run,
)
from parlance.eval.speech_sample import choose_sample, prepare_sample, read_fleurs_tsv
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import Mode, TranslationRequest
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import TranslationPipeline
from parlance.profiles import get_profile
from parlance.sources.audio import REPEATED_TEXT_WARNING, TranscriptSegment
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from tests.fakes import FakeChatModel, FakeTranscriber

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "audio" / "two_utterances.wav"
EN, TH = get_profile("en"), get_profile("th")


def _pipeline() -> TranslationPipeline:
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository([]),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(ROOT / "src" / "parlance" / "prompts"),
        chat_model=FakeChatModel(),
    )


def _item(**overrides: str) -> SpeechItem:
    values = {
        "id": "fleurs-test-1-en",
        "source_lang": "en",
        "target_lang": "th",
        "audio": FIXTURE.name,
        "audio_sha256": hashlib.sha256(FIXTURE.read_bytes()).hexdigest(),
        "transcript": "The cat sat on the mat.",
        "reference": "THE CAT SAT ON THE MAT.",
        "origin": "test",
        "review_status": "synthetic",
    }
    return SpeechItem(**{**values, **overrides})


# --- transcription metrics ---


def test_case_and_punctuation_are_not_errors() -> None:
    counts = transcription_errors("The cat, sat on the mat.", "the cat sat on the mat", EN)
    assert counts == ErrorCounts(char_errors=0, chars=17, word_errors=0, words=6)


def test_english_errors_are_counted_in_characters_and_words() -> None:
    counts = transcription_errors("the cat sat on the mat", "the bat sat on mat", EN)
    assert (counts.char_errors, counts.word_errors, counts.words) == (4, 2, 6)
    assert counts.wer == pytest.approx(2 / 6)


def test_thai_cer_ignores_spaces_and_wer_uses_the_thai_tokenizer() -> None:
    reference = "ผู้เอาประกันภัยต้องจ่ายเบี้ยประกันภัย"
    assert transcription_errors(reference, "ผู้เอาประกันภัย ต้องจ่าย เบี้ยประกันภัย", TH).cer == 0
    counts = transcription_errors(reference, "ผู้เอาประกันภัยต้องจ่ายเบี้ยประกัน", TH)
    assert counts.char_errors == 3  # ภัย dropped: ภ, the vowel mark and ย
    assert counts.word_errors >= 1
    assert counts.words == len(TH.tokenize(reference))


def test_error_counts_add_up_micro_averaged() -> None:
    total = ErrorCounts(1, 10, 1, 2) + ErrorCounts(3, 30, 0, 8)
    assert total.cer == pytest.approx(4 / 40)
    assert total.wer == pytest.approx(1 / 10)


# --- one item end to end ---


def test_evaluate_item_measures_transcription_and_both_translations() -> None:
    transcriber = FakeTranscriber(
        [
            TranscriptSegment(0.2, 1.2, "The bat sat"),
            TranscriptSegment(1.7, 2.7, "on the mat.", warning=REPEATED_TEXT_WARNING),
        ]
    )
    request = TranslationRequest(text="", source_lang="th", target_lang="en", mode=Mode.PLAIN)

    result = evaluate_item(_item(), FIXTURE.parent, transcriber, _pipeline(), request)

    assert result.model_transcript == "The bat sat on the mat."
    assert result.errors.char_errors == 1
    assert result.errors.word_errors == 1
    assert result.translation_from_transcript == "THE CAT SAT ON THE MAT."
    assert result.translation_from_model == "THE BAT SAT ON THE MAT."
    assert (result.source_lang, result.target_lang) == ("en", "th")  # from the item
    assert result.segments == 2
    assert result.repeated_text_segments == 1

    [summary] = summarize([result])
    assert summary.chrf_from_transcript == pytest.approx(100.0)
    assert 0 < summary.chrf_gap < 100
    assert "| en->th | 1 |" in summary_table([summary])


def test_no_speech_is_scored_not_crashed() -> None:
    request = TranslationRequest(text="", source_lang="en", target_lang="th")
    result = evaluate_item(_item(), FIXTURE.parent, FakeTranscriber([]), _pipeline(), request)
    assert result.model_transcript == ""
    assert result.translation_from_model == ""
    assert result.errors.cer == 1.0
    assert "model transcript: no speech found: nothing to translate" in result.warnings


def test_write_speech_run_is_not_listed_as_a_text_eval_run(tmp_path: Path) -> None:
    request = TranslationRequest(text="", source_lang="en", target_lang="th")
    result = evaluate_item(
        _item(),
        FIXTURE.parent,
        FakeTranscriber([TranscriptSegment(0, 1, "x")]),
        _pipeline(),
        request,
    )
    summary = write_speech_run(tmp_path / "run", [result], {"sample": "s", "review_status": "r"})
    assert sorted(p.name for p in (tmp_path / "run").iterdir()) == [
        "results.jsonl",
        "run.json",
        "summary.md",
    ]
    record = json.loads((tmp_path / "run" / "results.jsonl").read_text(encoding="utf-8"))
    assert record["cer"] == result.errors.cer
    assert "(r)" in summary


# --- sample file and FLEURS selection ---


def test_sample_file_rejects_duplicates(tmp_path: Path) -> None:
    path = tmp_path / "sample.jsonl"
    path.write_text(_item().model_dump_json() + "\n" + _item().model_dump_json() + "\n", "utf-8")
    with pytest.raises(SpeechSampleError, match="duplicate id"):
        load_speech_sample(path)


def _tsv(texts: dict[int, str]) -> str:
    return "".join(f"{i}\t{i}0.wav\t{t}\t{t.lower()}\tx\t1\tMALE\n" for i, t in texts.items())


def test_choose_sample_is_seeded_parallel_and_disjoint_per_direction() -> None:
    rows = {
        "th": read_fleurs_tsv(_tsv({i: f"ไทย {i}" for i in range(1, 11)})),
        "en": read_fleurs_tsv(_tsv({i: f"English {i}" for i in range(1, 12)})),
    }
    items = choose_sample(rows, per_direction=3, seed=1)

    assert items == choose_sample(rows, per_direction=3, seed=1)
    assert [i.source_lang for i in items] == ["th"] * 3 + ["en"] * 3
    sentences = [i.id.split("-")[2] for i in items]
    assert len(set(sentences)) == 6  # different sentences in each direction
    first = items[0]
    number = first.id.split("-")[2]
    assert first.transcript == f"ไทย {number}"
    assert first.reference == f"English {number}"
    assert first.audio == f"th/{number}0.wav"
    with pytest.raises(ValueError, match="need 22"):
        choose_sample(rows, per_direction=11)


def test_prepare_existing_sample_only_verifies_present_audio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "en").mkdir()
    (tmp_path / "en" / FIXTURE.name).write_bytes(FIXTURE.read_bytes())
    item = _item(audio=f"en/{FIXTURE.name}")
    sample = tmp_path / "sample.jsonl"
    sample.write_text(item.model_dump_json() + "\n", encoding="utf-8")
    monkeypatch.setattr(speech_sample, "_get", lambda _url: pytest.fail("no download expected"))

    assert prepare_sample(sample, tmp_path, log=lambda _line: None) == [item]

    (tmp_path / "en" / FIXTURE.name).write_bytes(b"changed")
    with pytest.raises(ValueError, match="checksum differs"):
        prepare_sample(sample, tmp_path, log=lambda _line: None)
