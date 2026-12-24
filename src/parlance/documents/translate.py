"""Translate a whole `Document` block by block with the pipeline (PAR-80).

Each block is one `TranslationPipeline.translate` call, with the same glossary,
translation memory and register as a single request. Document context is the
block's heading path plus the previous block's source text, passed as
``context_before``; the prompt only uses it in modes with the ``context`` feature
(``full``), so documents should normally be translated in ``full``.

A block whose model call fails (`ModelCallError`: timeout, rate limit, provider
error) is kept in the source language and listed in the report; the rest of the
document goes on. Anything else (unknown language or model, missing back-end) is a
request error and fails the whole document before any model call.

Document-level context (PAR-174), with its features on:

- `summary` and `defined_terms` are computed once from the whole document's source
  (`TranslationPipeline.document_context`) before the first block, and put in every
  block's request; their cost is added to the report. A failed call only warns.
- `window` gives each block its neighbouring blocks' source and the model's own
  translations of the blocks before it. Those exist only once the earlier blocks are
  done, so **with `window` the blocks are translated one after another** whatever
  ``concurrency`` says: a document takes about as many model-call latencies as it has
  blocks, instead of that divided by ``concurrency``. The other features keep the
  parallel pool.
"""

from collections.abc import Callable, Collection, Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import Protocol

from pydantic import BaseModel

from parlance.documents.report import (
    SHORT_SEGMENT_CHARS,
    BlockOutcome,
    DocumentReport,
    build_report,
)
from parlance.errors import ModelCallError
from parlance.models import LangPair, TranslationRequest, Usage
from parlance.pipeline.modes import Variant, resolve
from parlance.pipeline.runner import DocumentContext, TranslationPipeline
from parlance.profiles import get_profile, resolve_register
from parlance.sources import segmentation
from parlance.sources.base import Block, Document

# Separates the heading path from the previous block in ``context_before``.
CONTEXT_SEPARATOR = "\n"
# Characters of the previous block kept as context (long clauses are cut at the start).
MAX_CONTEXT_CHARS = 600
DOCUMENT_CONTEXT_FAILED_WARNING = (
    "document context failed ({error}); translated without the summary and defined terms"
)


class DocumentCancelledError(Exception):
    """The caller asked to stop (``stop`` returned True): no further block is translated."""


class DocumentProgress(Protocol):
    """Follows a document as it is translated (the UI's progress, PAR-151); may stop it."""

    def started(self, blocks: int) -> None:
        """The document is read: ``blocks`` paragraphs and cells will be translated."""

    def block_done(self, outcome: BlockOutcome) -> None:
        """One block is finished (called on the translating thread, in block order)."""

    def should_stop(self) -> bool:
        """True to stop before the next block's model call."""


class TranslatedDocument(BaseModel):
    """The source document, one outcome per block (same order) and the report."""

    document: Document
    blocks: list[BlockOutcome]
    report: DocumentReport


class _OneBlock:
    """A `Source` holding one block, so its segments keep the block's kind and path."""

    def __init__(self, block: Block) -> None:
        self._block = block

    def load(self) -> Document:
        return Document(blocks=[self._block])


def translate_document(
    pipeline: TranslationPipeline,
    document: Document,
    request: TranslationRequest,
    *,
    concurrency: int = 1,
    on_block: Callable[[BlockOutcome], None] | None = None,
    only: Collection[int] | None = None,
    stop: Callable[[], bool] | None = None,
    existing: Mapping[int, str] | None = None,
    window_size: int = 2,
) -> TranslatedDocument:
    """Translate every block of ``document`` with ``request``'s languages and mode.

    ``request.text`` and ``request.context_before`` are ignored (each block sets its
    own). With ``concurrency`` > 1, up to that many blocks are translated at once;
    the outcomes still come back in block order. ``on_block`` is called on the
    calling thread as each block finishes. With ``only``, just the blocks at those
    indices are translated; the others come back ``skipped`` with their source text,
    and still give the translated blocks their context (an incremental re-translation).
    ``stop`` is asked before each block: once it returns True, no further block is
    started (calls already in flight finish) and `DocumentCancelledError` is raised.
    It is also asked before the document-context calls.

    With the `window` feature, ``window_size`` blocks before and after are shown, and
    the translations of up to ``window_size`` blocks before. ``existing`` maps a block
    index to a translation made earlier: with ``only``, a skipped block's earlier
    translation is what the next blocks see as its translation.
    """
    if concurrency < 1:
        raise ValueError(f"concurrency must be at least 1, got {concurrency}")
    if window_size < 1:
        raise ValueError(f"window_size must be at least 1, got {window_size}")
    variant, pair = validate_request(pipeline, request)
    if stop is not None and stop():
        raise DocumentCancelledError("the translation was cancelled")
    context = _document_context(pipeline, document, request)
    request = request.model_copy(update=context.request_fields())

    jobs = [
        (index, block, _context(document.blocks, index))
        for index, block in enumerate(document.blocks)
    ]
    neighbours = [i for i, b in enumerate(document.blocks) if has_text_to_translate(b.text)]
    outcomes: list[BlockOutcome] = []

    def window_fields(index: int) -> dict[str, object]:
        if not variant.features.window or index not in neighbours:
            return {}
        at = neighbours.index(index)
        before = neighbours[max(0, at - window_size) : at]
        after = neighbours[at + 1 : at + 1 + window_size]
        targets = [t for t in (_translation_of(outcomes, existing, j) for j in before) if t]
        return {
            "preceding_source": [document.blocks[j].text for j in before],
            "following_source": [document.blocks[j].text for j in after],
            "preceding_target": targets,
        }

    def run(job: tuple[int, Block, str | None]) -> BlockOutcome:
        index, block, block_context = job
        if stop is not None and stop():
            raise DocumentCancelledError("the translation was cancelled")
        if only is not None and index not in only:
            return BlockOutcome(index=index, block=block, status="skipped", text=block.text)
        return _translate_block(
            pipeline, request, index, block, block_context, window=window_fields(index)
        )

    if concurrency == 1 or variant.features.window:
        for job in jobs:
            outcome = run(job)
            outcomes.append(outcome)
            if on_block:
                on_block(outcome)
    else:
        pool = ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="parlance-doc")
        try:
            for outcome in pool.map(run, jobs):  # map keeps block order
                outcomes.append(outcome)
                if on_block:
                    on_block(outcome)
        except BaseException:
            # Ctrl-C, a database error or a failing callback: drop queued blocks instead
            # of paying for model calls whose results would be thrown away.
            pool.shutdown(wait=False, cancel_futures=True)
            raise
        pool.shutdown()

    report = build_report(
        outcomes,
        mode=variant.label,
        lang_pair=str(pair),
        prompt_version=(
            pipeline.prompt_template_id_for(variant.features, [request])
            if variant.features.engine == "llm"
            else None
        ),
        memory_on=variant.features.memory,
        document_usage=context.usage,
        document_warnings=context.warnings,
    )
    return TranslatedDocument(document=document, blocks=outcomes, report=report)


def document_text(document: Document) -> str:
    """The whole document's source, one block per line: what the summary and defined terms read."""
    return "\n".join(b.text for b in document.blocks if has_text_to_translate(b.text))


def _document_context(
    pipeline: TranslationPipeline, document: Document, request: TranslationRequest
) -> DocumentContext:
    try:
        return pipeline.document_context(request, document_text(document))
    except ModelCallError as exc:  # a rate limit: the blocks still get translated
        cause = exc.__cause__ or exc
        return DocumentContext(
            usage=Usage(),
            warnings=[DOCUMENT_CONTEXT_FAILED_WARNING.format(error=type(cause).__name__)],
        )


def _translation_of(
    outcomes: list[BlockOutcome], existing: Mapping[int, str] | None, index: int
) -> str | None:
    """Block ``index``'s translation so far: this run's, else an earlier one; None if neither."""
    if index < len(outcomes) and outcomes[index].status == "translated":
        return outcomes[index].text
    if existing is not None and index in existing:
        return existing[index]
    return None


def validate_request(
    pipeline: TranslationPipeline, request: TranslationRequest
) -> tuple[Variant, LangPair]:
    """Raise request errors (unknown mode, language, register or model) before any work."""
    variant = resolve(request)
    source = get_profile(request.source_lang)
    target = get_profile(request.target_lang)
    resolve_register(target, request.register_id)
    if variant.features.engine == "llm":
        pipeline.chat_model_for(variant.model)
    pair = LangPair(
        source_lang=source.code,
        target_lang=target.code,
        source_locale=request.source_locale or source.default_locale,
        target_locale=request.target_locale or target.default_locale,
    )
    return variant, pair


def _context(blocks: list[Block], index: int) -> str | None:
    """Heading path and the previous block's source text, for ``context_before``."""
    parts: list[str] = []
    path = blocks[index].path
    if path:
        parts.append(" > ".join(path))
    if index > 0:
        previous = blocks[index - 1].text
        if previous not in path:
            parts.append(previous[-MAX_CONTEXT_CHARS:])
    return CONTEXT_SEPARATOR.join(parts) or None


def has_text_to_translate(text: str) -> bool:
    """False for blocks with no letters at all: numbers, amounts, codes, punctuation."""
    return any(char.isalpha() for char in text)


def _translate_block(
    pipeline: TranslationPipeline,
    request: TranslationRequest,
    index: int,
    block: Block,
    context: str | None,
    *,
    window: Mapping[str, object] | None = None,
) -> BlockOutcome:
    if not has_text_to_translate(block.text):
        return BlockOutcome(index=index, block=block, status="skipped", text=block.text)
    block_request = request.model_copy(
        update={"text": block.text, "context_before": context, **(window or {})}
    )
    source = _OneBlock(block)
    # The same split the pipeline makes (no glossary or memory lookup), to count segments.
    segments = segmentation.segment(source.load(), get_profile(request.source_lang))
    if not segments:
        return BlockOutcome(index=index, block=block, status="skipped", text=block.text)
    short = sum(len(s.text) < SHORT_SEGMENT_CHARS for s in segments) if len(segments) > 1 else 0
    try:
        result = pipeline.translate(block_request, source)
    except ModelCallError as exc:
        # The message can echo the request (customer text): keep the type only.
        cause = exc.__cause__ or exc
        return BlockOutcome(
            index=index,
            block=block,
            status="failed",
            text=block.text,
            segments=len(segments),
            short_segments=short,
            error=type(cause).__name__,
        )
    return BlockOutcome(
        index=index,
        block=block,
        status="translated",
        text=result.text,
        segments=result.segments,
        short_segments=short,
        model=result.model,
        terms=result.terms,
        memory_matches=len(result.memory),
        usage=result.usage,
        warnings=result.warnings,
    )
