"""Speech evaluation: transcription and translation quality, measured apart (PAR-92).

For each recording the eval
1. transcribes it through the shipped path (`AudioSource` + the transcriber) and scores
   the transcript against the human one: CER and WER (`transcription_errors`);
2. translates the **human** transcript and the **model** transcript through the same
   subtitle path (`translate_captions`, same request) and scores both against the human
   reference translation with chrF.

chrF(human transcript) is translation quality on its own; the difference to
chrF(model transcript) is what transcription errors cost the translation. So a bad
subtitle can be traced to the step that broke it.

Error rates are micro-averaged (total edits / total reference length). Text is compared
after the source profile's `normalize` with punctuation removed; CER ignores spaces
(Thai spacing is not consistent), WER uses the profile's tokenizer. Numbers written as
digits on one side and words on the other count as errors.
"""

import json
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

from pydantic import BaseModel, ValidationError
from rapidfuzz.distance import Levenshtein

from parlance.eval.metrics import chrf
from parlance.models import TranslationRequest
from parlance.pipeline.runner import TranslationPipeline
from parlance.profiles import LanguageProfile, get_profile
from parlance.sources.audio import (
    END_KEY,
    REPEATED_TEXT_WARNING,
    START_KEY,
    WARNING_KEY,
    AudioSource,
    Transcriber,
)
from parlance.sources.base import Block, Document
from parlance.subtitles.translate import translate_captions


class SpeechSampleError(ValueError):
    """Malformed speech sample; the message names the line."""


class SpeechItem(BaseModel):
    """One recording with its human transcript and human reference translation."""

    id: str
    source_lang: str
    target_lang: str
    audio: str  # path relative to the audio directory
    audio_sha256: str
    transcript: str  # what was said (human)
    reference: str  # human translation of the transcript
    origin: str  # where the recording and texts come from
    review_status: str  # who checked the texts; say it wherever results are shown


def load_speech_sample(path: Path) -> list[SpeechItem]:
    items: list[SpeechItem] = []
    seen: set[str] = set()
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            item = SpeechItem.model_validate_json(line)
            get_profile(item.source_lang), get_profile(item.target_lang)
        except (ValidationError, ValueError) as error:
            raise SpeechSampleError(f"{path}:{line_no}: {error}") from error
        if item.id in seen:
            raise SpeechSampleError(f"{path}:{line_no}: duplicate id {item.id}")
        seen.add(item.id)
        items.append(item)
    return items


@dataclass(frozen=True)
class ErrorCounts:
    """Edit counts against a reference transcript (sum these, then divide)."""

    char_errors: int
    chars: int
    word_errors: int
    words: int

    def __add__(self, other: "ErrorCounts") -> "ErrorCounts":
        return ErrorCounts(
            self.char_errors + other.char_errors,
            self.chars + other.chars,
            self.word_errors + other.word_errors,
            self.words + other.words,
        )

    @property
    def cer(self) -> float:
        return self.char_errors / self.chars if self.chars else float("nan")

    @property
    def wer(self) -> float:
        return self.word_errors / self.words if self.words else float("nan")


def comparable_text(text: str, profile: LanguageProfile) -> str:
    """Profile-normalized text without punctuation or symbols, single-spaced."""
    kept = "".join(
        " " if unicodedata.category(char)[0] in "PS" else char for char in profile.normalize(text)
    )
    return " ".join(kept.split())


def transcription_errors(reference: str, hypothesis: str, profile: LanguageProfile) -> ErrorCounts:
    ref, hyp = comparable_text(reference, profile), comparable_text(hypothesis, profile)
    ref_chars, hyp_chars = ref.replace(" ", ""), hyp.replace(" ", "")
    ref_words, hyp_words = profile.tokenize(ref), profile.tokenize(hyp)
    return ErrorCounts(
        char_errors=Levenshtein.distance(ref_chars, hyp_chars),
        chars=len(ref_chars),
        word_errors=Levenshtein.distance(ref_words, hyp_words),
        words=len(ref_words),
    )


@dataclass
class SpeechResult:
    """Everything measured for one recording."""

    id: str
    source_lang: str
    target_lang: str
    transcript: str
    model_transcript: str
    errors: ErrorCounts
    reference: str
    translation_from_transcript: str  # MT of the human transcript
    translation_from_model: str  # MT of the model transcript
    segments: int
    repeated_text_segments: int
    untranslated_cues: int
    cost_usd: float
    warnings: list[str] = field(default_factory=list)

    @property
    def pair(self) -> str:
        return f"{self.source_lang}->{self.target_lang}"

    def to_json(self) -> str:
        record = asdict(self)
        record["cer"], record["wer"] = self.errors.cer, self.errors.wer
        return json.dumps(record, ensure_ascii=False)


def _translate(
    pipeline: TranslationPipeline, document: Document, request: TranslationRequest
) -> tuple[str, int, float, list[str]]:
    if not document.blocks:
        return "", 0, 0.0, ["no speech found: nothing to translate"]
    translated = translate_captions(pipeline, document, request)
    target = get_profile(request.target_lang)
    text = target.sentence_separator.join(cue.text for cue in translated.cues)
    cost = sum(result.usage.cost_usd or 0.0 for result in translated.results)
    return text, translated.untranslated, cost, translated.warnings


def evaluate_item(
    item: SpeechItem,
    audio_dir: Path,
    transcriber: Transcriber,
    pipeline: TranslationPipeline,
    request: TranslationRequest,
) -> SpeechResult:
    """Transcribe, score, and translate both transcripts of one recording."""
    source = get_profile(item.source_lang)
    document = AudioSource(audio_dir / item.audio, source, transcriber).load()
    model_transcript = source.sentence_separator.join(block.text for block in document.blocks)
    item_request = request.model_copy(
        update={"source_lang": item.source_lang, "target_lang": item.target_lang}
    )
    human = Document(
        blocks=[
            Block(kind="caption", text=item.transcript, metadata={START_KEY: "0", END_KEY: "0"})
        ]
    )
    from_transcript, untranslated_human, cost_human, warnings_human = _translate(
        pipeline, human, item_request
    )
    from_model, untranslated_model, cost_model, warnings_model = _translate(
        pipeline, document, item_request
    )
    return SpeechResult(
        id=item.id,
        source_lang=item.source_lang,
        target_lang=item.target_lang,
        transcript=item.transcript,
        model_transcript=model_transcript,
        errors=transcription_errors(item.transcript, model_transcript, source),
        reference=item.reference,
        translation_from_transcript=from_transcript,
        translation_from_model=from_model,
        segments=len(document.blocks),
        repeated_text_segments=sum(
            1 for b in document.blocks if b.metadata.get(WARNING_KEY) == REPEATED_TEXT_WARNING
        ),
        untranslated_cues=untranslated_human + untranslated_model,
        cost_usd=cost_human + cost_model,
        warnings=[f"human transcript: {w}" for w in warnings_human]
        + [f"model transcript: {w}" for w in warnings_model],
    )


def run_speech_eval(
    items: Sequence[SpeechItem],
    audio_dir: Path,
    transcriber: Transcriber,
    pipeline: TranslationPipeline,
    request: TranslationRequest,
    *,
    on_item: Callable[[int, int], None] | None = None,
) -> list[SpeechResult]:
    results = []
    for done, item in enumerate(items, start=1):
        results.append(evaluate_item(item, audio_dir, transcriber, pipeline, request))
        if on_item is not None:
            on_item(done, len(items))
    return results


@dataclass(frozen=True)
class PairSummary:
    pair: str
    items: int
    errors: ErrorCounts
    chrf_from_transcript: float
    chrf_from_model: float
    repeated_text_segments: int
    untranslated_cues: int
    cost_usd: float

    @property
    def chrf_gap(self) -> float:
        """chrF lost to transcription errors."""
        return self.chrf_from_transcript - self.chrf_from_model


def summarize(results: Sequence[SpeechResult]) -> list[PairSummary]:
    summaries = []
    for pair in sorted({r.pair for r in results}):
        group = [r for r in results if r.pair == pair]
        errors = ErrorCounts(0, 0, 0, 0)
        for result in group:
            errors += result.errors
        references = [r.reference for r in group]
        from_transcript = [r.translation_from_transcript for r in group]
        summaries.append(
            PairSummary(
                pair=pair,
                items=len(group),
                errors=errors,
                chrf_from_transcript=chrf(from_transcript, references),
                chrf_from_model=chrf([r.translation_from_model for r in group], references),
                repeated_text_segments=sum(r.repeated_text_segments for r in group),
                untranslated_cues=sum(r.untranslated_cues for r in group),
                cost_usd=sum(r.cost_usd for r in group),
            )
        )
    return summaries


def summary_table(summaries: Sequence[PairSummary]) -> str:
    """Markdown table: one row per direction."""
    lines = [
        "| Direction | Items | CER | WER | chrF (human transcript) | chrF (model transcript) "
        "| Lost to transcription | Repeated-text segments | Untranslated cues | Cost |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for s in summaries:
        lines.append(
            f"| {s.pair} | {s.items} | {100 * s.errors.cer:.1f}% | {100 * s.errors.wer:.1f}% "
            f"| {s.chrf_from_transcript:.1f} | {s.chrf_from_model:.1f} | {s.chrf_gap:.1f} "
            f"| {s.repeated_text_segments} | {s.untranslated_cues} | ${s.cost_usd:.4f} |"
        )
    return "\n".join(lines)


def write_speech_run(
    run_dir: Path, results: Sequence[SpeechResult], run_info: dict[str, object]
) -> str:
    """Write results.jsonl, run.json and summary.md; return the summary.

    Not ``manifest.json``: the eval results page lists only text eval runs.
    """
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "results.jsonl").write_text(
        "".join(result.to_json() + "\n" for result in results), encoding="utf-8"
    )
    (run_dir / "run.json").write_text(
        json.dumps(run_info, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8"
    )
    summary = "\n".join(
        [
            "# Speech eval: transcription and translation measured apart",
            "",
            f"- Sample: `{run_info.get('sample')}` ({run_info.get('review_status')})",
            f"- Transcriber: {run_info.get('transcriber')} | models: {run_info.get('models')}",
            f"- Translation: mode `{run_info.get('mode')}`, model `{run_info.get('llm_model')}`",
            "",
            summary_table(summarize(results)),
            "",
            "CER/WER: model transcript vs the human transcript (micro-averaged, punctuation "
            "removed, CER without spaces). chrF: translation vs the human reference. "
            "'Lost to transcription' = chrF from the human transcript minus chrF from the "
            "model transcript.",
            "",
        ]
    )
    (run_dir / "summary.md").write_text(summary, encoding="utf-8")
    return summary
