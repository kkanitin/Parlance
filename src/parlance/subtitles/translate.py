"""Translate timed caption blocks into subtitle cues with the pipeline (PAR-91).

Cues are sent in windows of `WINDOW_CUES` consecutive caption blocks, one pipeline
call per window, so each cue is translated next to its neighbours in every mode (a
sentence often runs across cues). With the ``context`` feature (``full``), the last
`CONTEXT_CUES` source cues before the window are also passed as ``context_before``.
Glossary, translation memory, register and the term post-check apply as for text.

The pipeline returns one text per window: `stages.assemble` joins blocks with
`stages.PARAGRAPH_SEPARATOR`, so the text splits back into one chunk per cue. The
split is used only when the model kept the segment numbering and the chunk count
equals the cue count; otherwise that window is translated again one cue at a time.
A cue whose call still fails keeps its source text and a warning. Text never moves
to another cue's times: an untranslated subtitle is better than a misplaced one.

``stop`` (the UI's cancel, PAR-153) is asked before every model call; once it says
yes, no further call starts and `CaptionsCancelledError` is raised (nothing is kept).
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from parlance.errors import ModelCallError
from parlance.models import TranslationRequest, TranslationResult
from parlance.pipeline import stages
from parlance.pipeline.runner import NUMBERING_WARNING, TranslationPipeline
from parlance.sources.audio import END_KEY, START_KEY, WARNING_KEY
from parlance.sources.base import Block, Document
from parlance.subtitles.formats import SubtitleCue, parse_seconds

WINDOW_CUES = 8
CONTEXT_CUES = 2
UNTRANSLATED_WARNING = "not translated ({error}): the source text is kept"


class CaptionsCancelledError(Exception):
    """Translation stopped because ``stop`` asked it to, before the next model call."""


Stop = Callable[[], bool]


@dataclass
class TranslatedCaptions:
    """One cue per caption block (same order and times), plus every pipeline result."""

    cues: list[SubtitleCue]
    results: list[TranslationResult] = field(default_factory=list)
    # Window-level warnings from the pipeline (e.g. extra text), prefixed with the cues.
    warnings: list[str] = field(default_factory=list)

    @property
    def untranslated(self) -> int:
        return sum(1 for cue in self.cues if any("not translated" in w for w in cue.warnings))


class _Blocks:
    """A `Source` over some blocks, so their segments keep block kind and order."""

    def __init__(self, blocks: list[Block]) -> None:
        self._blocks = blocks

    def load(self) -> Document:
        return Document(blocks=self._blocks)


def translate_captions(
    pipeline: TranslationPipeline,
    document: Document,
    request: TranslationRequest,
    *,
    window: int = WINDOW_CUES,
    on_window: Callable[[TranslatedCaptions, int], None] | None = None,
    stop: Stop | None = None,
) -> TranslatedCaptions:
    """Translate every caption block of ``document`` with ``request``'s settings.

    ``request.text`` and ``request.context_before`` are replaced per window.
    ``on_window(so_far, total)`` hears the cues (and results) so far after each window,
    and the total number of cues. ``stop`` is asked before each model call
    (`CaptionsCancelledError`). Errors other than a failed model call (unknown language
    or model, missing back-end) propagate.
    """
    if window < 1:
        raise ValueError(f"window must be at least 1, got {window}")
    blocks = document.blocks
    times = [_times(index, block) for index, block in enumerate(blocks)]
    output = TranslatedCaptions(cues=[])
    for first in range(0, len(blocks), window):
        group = blocks[first : first + window]
        texts, cue_warnings = _translate_window(
            pipeline, request, blocks, first, group, output=output, stop=stop
        )
        for offset, block in enumerate(group):
            start, end = times[first + offset]
            transcription = block.metadata.get(WARNING_KEY)
            warnings = ((transcription,) if transcription else ()) + cue_warnings[offset]
            output.cues.append(SubtitleCue(start, end, block.text, texts[offset], warnings))
        if on_window is not None:
            on_window(output, len(blocks))
    return output


def _translate_window(
    pipeline: TranslationPipeline,
    request: TranslationRequest,
    blocks: list[Block],
    first: int,
    group: list[Block],
    *,
    output: TranslatedCaptions,
    stop: Stop | None,
) -> tuple[list[str], list[tuple[str, ...]]]:
    _check_stop(stop)
    try:
        result = pipeline.translate(_request(request, blocks, first, group), _Blocks(group))
    except ModelCallError:
        result = None
    if result is not None:
        output.results.append(result)
        chunks = result.text.split(stages.PARAGRAPH_SEPARATOR)
        if (
            NUMBERING_WARNING not in result.warnings
            and len(chunks) == len(group)
            and all(chunk.strip() for chunk in chunks)
        ):
            label = _cue_label(first, len(group))
            output.warnings += [f"{label}: {warning}" for warning in result.warnings]
            return [" ".join(chunk.split()) for chunk in chunks], [()] * len(group)
        if len(group) == 1:  # one cue: its text is the whole answer, numbered or not
            return [" ".join(result.text.split()) or group[0].text], [tuple(result.warnings)]
    texts: list[str] = []
    warnings: list[tuple[str, ...]] = []
    for offset, block in enumerate(group):
        text, cue_warnings = _translate_one(
            pipeline, request, blocks, first + offset, output, stop=stop
        )
        texts.append(text or block.text)
        warnings.append(cue_warnings)
    return texts, warnings


def _translate_one(
    pipeline: TranslationPipeline,
    request: TranslationRequest,
    blocks: list[Block],
    index: int,
    output: TranslatedCaptions,
    *,
    stop: Stop | None,
) -> tuple[str, tuple[str, ...]]:
    block = blocks[index]
    _check_stop(stop)
    try:
        result = pipeline.translate(_request(request, blocks, index, [block]), _Blocks([block]))
    except ModelCallError as error:
        cause = type(error.__cause__ or error).__name__
        return block.text, (UNTRANSLATED_WARNING.format(error=cause),)
    output.results.append(result)
    text = " ".join(result.text.split())
    if not text:
        return block.text, (UNTRANSLATED_WARNING.format(error="empty answer"),)
    return text, tuple(result.warnings)


def _check_stop(stop: Stop | None) -> None:
    if stop is not None and stop():
        raise CaptionsCancelledError


def _request(
    request: TranslationRequest, blocks: list[Block], first: int, group: list[Block]
) -> TranslationRequest:
    before = blocks[max(0, first - CONTEXT_CUES) : first]
    return request.model_copy(
        update={
            "text": stages.PARAGRAPH_SEPARATOR.join(block.text for block in group),
            "context_before": " ".join(block.text for block in before) or None,
        }
    )


def _times(index: int, block: Block) -> tuple[int, int]:
    try:
        start, end = block.metadata[START_KEY], block.metadata[END_KEY]
    except KeyError as error:  # never put the cue's text in the message
        raise ValueError(f"Block {index + 1} has no start/end time") from error
    return parse_seconds(start), parse_seconds(end)


def _cue_label(first: int, count: int) -> str:
    return f"cue {first + 1}" if count == 1 else f"cues {first + 1}-{first + count}"
