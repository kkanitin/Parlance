"""What happened to each block of a translated document, and the per-document report.

The report holds **no customer text** (counts, block indices, kinds, error types and
warning constants only), so it is safe in an HTTP header, a log line or a trace.
"""

from typing import Literal

from pydantic import BaseModel, Field

from parlance.models import TermReport, Usage
from parlance.sources.base import Block

BlockStatus = Literal["translated", "failed", "skipped"]

# A segment this short (in characters) inside a block split into several segments is
# counted as a probable over-split (Thai `crfcut` cuts long legal clauses at spaces).
SHORT_SEGMENT_CHARS = 12


class BlockOutcome(BaseModel):
    """One source block: its translation, or its source text when failed or skipped."""

    index: int  # position in Document.blocks
    block: Block  # the source block, metadata (DOCX locator, table cell) included
    status: BlockStatus
    text: str  # the translation; the source text when failed or skipped
    segments: int = 0
    short_segments: int = 0  # segments under SHORT_SEGMENT_CHARS in a multi-segment block
    error: str | None = None  # the exception type of a failed block, never its message
    model: str | None = None  # the model that answered (translated blocks)
    terms: TermReport = Field(default_factory=TermReport)
    memory_matches: int = 0
    usage: Usage = Field(default_factory=Usage)
    warnings: list[str] = Field(default_factory=list)


class FailedBlock(BaseModel):
    index: int
    kind: str
    error: str  # exception type only: provider messages can echo the request


class DocumentReport(BaseModel):
    """Per-document summary of a translation run (no customer text)."""

    mode: str
    model: str | None  # None when no block reached a model
    lang_pair: str
    prompt_version: str | None
    blocks: int
    translated: int
    failed: int
    skipped: int  # nothing to translate (numbers, codes) or empty after segmenting
    failed_blocks: list[FailedBlock] = Field(default_factory=list)
    segments: int  # segments sent to the model (translated blocks only)
    segments_failed: int  # segments in blocks that failed
    blocks_split: int  # translated blocks the sentence splitter cut into several segments
    short_segments: int  # probable over-splits; see SHORT_SEGMENT_CHARS
    terms_hit: int
    terms_missed: int
    terms_forbidden: int
    term_accuracy: float | None  # hit / (hit + missed); None when no term was checked
    # Share of translated blocks with at least one translation memory example in the
    # prompt; None when the mode has no translation memory.
    memory_hit_rate: float | None
    usage: Usage
    warnings: dict[str, int] = Field(default_factory=dict)  # warning constant -> blocks
    # Blocks read by OCR (scanned pages, images): their text is only as good as the OCR.
    ocr_blocks: int = 0
    # PDF pages with no text that OCR did not read (no engine): missing from the output.
    unread_pages: list[int] = Field(default_factory=list)
    # Warnings about the whole document, not a block: the summary or defined-term calls
    # (PAR-174). Their cost is in `usage`.
    document_warnings: list[str] = Field(default_factory=list)


def build_report(
    outcomes: list[BlockOutcome],
    *,
    mode: str,
    lang_pair: str,
    prompt_version: str | None,
    memory_on: bool,
    document_usage: Usage | None = None,
    document_warnings: list[str] | None = None,
) -> DocumentReport:
    """Add up the blocks; ``document_usage`` is the document-context calls' cost (PAR-174)."""
    translated = [o for o in outcomes if o.status == "translated"]
    failed = [o for o in outcomes if o.status == "failed"]
    hit = sum(len(o.terms.hit) for o in translated)
    missed = sum(len(o.terms.missed) for o in translated)
    usage = document_usage or Usage()
    for outcome in outcomes:
        usage = usage + outcome.usage
    warnings: dict[str, int] = {}
    for outcome in translated:
        for warning in dict.fromkeys(outcome.warnings):
            warnings[warning] = warnings.get(warning, 0) + 1
    models = list(dict.fromkeys(o.model for o in translated if o.model))
    return DocumentReport(
        mode=mode,
        model=", ".join(models) or None,
        lang_pair=lang_pair,
        prompt_version=prompt_version,
        blocks=len(outcomes),
        translated=len(translated),
        failed=len(failed),
        skipped=sum(o.status == "skipped" for o in outcomes),
        failed_blocks=[
            FailedBlock(index=o.index, kind=o.block.kind, error=o.error or "Error") for o in failed
        ],
        segments=sum(o.segments for o in translated),
        segments_failed=sum(o.segments for o in failed),
        blocks_split=sum(o.segments > 1 for o in translated),
        short_segments=sum(o.short_segments for o in translated),
        terms_hit=hit,
        terms_missed=missed,
        terms_forbidden=sum(len(o.terms.forbidden_used) for o in translated),
        term_accuracy=None if hit + missed == 0 else hit / (hit + missed),
        memory_hit_rate=(
            sum(o.memory_matches > 0 for o in translated) / len(translated)
            if memory_on and translated
            else None
        ),
        usage=usage,
        warnings=warnings,
        document_warnings=list(document_warnings or []),
    )
