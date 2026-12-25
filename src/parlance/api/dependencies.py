"""Back-ends and request handling shared by the JSON endpoints and the UI (ADR 0009).

A UI route calls the same dependency and function as its JSON endpoint, so the
two cannot drift: tests that override `get_pipeline` cover both.
"""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import Depends, Form, HTTPException, Request
from sqlalchemy.exc import OperationalError

from parlance.config import get_settings
from parlance.db import get_engine
from parlance.documents.service import (
    DocumentLimits,
    DocumentTooLargeError,
    DocumentTranslation,
    OcrOptions,
    UnsupportedDocumentError,
    translate_file,
)
from parlance.documents.translate import DocumentCancelledError, DocumentProgress
from parlance.domains import DEFAULT_DOMAIN
from parlance.errors import ModelCallError, RequestError
from parlance.eval.runs import RunNotFoundError, RunStore
from parlance.glossary.repository import GlossaryRepository
from parlance.models import ReviewDecision, ReviewOutcome, TranslationRequest, TranslationResult
from parlance.pipeline.factory import (
    build_glossary,
    build_pipeline,
    build_scorer,
    build_writable_memory,
    configured_machines,
)
from parlance.pipeline.runner import PipelineConfigError, TranslationPipeline
from parlance.scoring.models import ScoreResponse, ScoringRequest
from parlance.scoring.scorer import Scorer
from parlance.scoring.storage import PostgresScorecardRepository, ScorecardRepository
from parlance.sources.audio import (
    FfmpegMissingError,
    MediaSourceError,
    RecordingTooLongError,
    TranscriberUnavailableError,
    build_transcriber,
)
from parlance.sources.base import DocumentSourceError
from parlance.sources.ocr import OcrEngineError, build_ocr_engine
from parlance.subtitles.service import (
    MediaOptions,
    MediaProgress,
    MediaTooLargeError,
    MediaTranslation,
    NoSpeechError,
    SubtitleFormat,
    UnsupportedMediaError,
    translate_media,
)
from parlance.subtitles.translate import CaptionsCancelledError
from parlance.terminology_qa import PairReport, TerminologyChecker, TerminologyQaRequest
from parlance.translation_memory.repository import WritableTranslationMemoryRepository
from parlance.translation_memory.review import write_reviews

logger = logging.getLogger(__name__)

# The detail of every unexpected (500) error: the exception's message may echo the request.
# The UI's error panel shows the same text.
INTERNAL_ERROR_DETAIL = "Something went wrong. See the server log."
# Added to a 502 when the provider refused the key or none is set (PAR-117).
NO_API_KEY_HINT = (
    "The model's API key is missing or was refused. Set the provider's key "
    "(for example ANTHROPIC_API_KEY) in .env and restart Parlance."
)


@lru_cache
def get_pipeline() -> TranslationPipeline:
    """One pipeline per process; Google is enabled only when a key is configured."""
    settings = get_settings()
    return build_pipeline(settings, machines=configured_machines(settings))


PipelineDep = Annotated[TranslationPipeline, Depends(get_pipeline)]


@lru_cache
def get_review_memory() -> WritableTranslationMemoryRepository:
    """The Postgres translation memory that `POST /review` writes to (and translate reads)."""
    return build_writable_memory(get_settings())


ReviewMemoryDep = Annotated[WritableTranslationMemoryRepository, Depends(get_review_memory)]

# Segments per `POST /review` request, and per batch loaded into the review page.
MAX_REVIEW_SEGMENTS = 500


def internal_error(exc: Exception, what: str) -> HTTPException:
    """A 500 for an unexpected error: only its type is logged, and the detail is fixed.

    The message of an unexpected error (a pydantic `ValidationError` prints its input)
    may hold request text, so it reaches neither the log nor the response.
    """
    logger.error("%s failed: %s", what, type(exc).__name__)
    return HTTPException(status_code=500, detail=INTERNAL_ERROR_DETAIL)


def translate_or_http_error(
    pipeline: TranslationPipeline, request: TranslationRequest
) -> TranslationResult:
    """Translate, mapping pipeline errors to HTTP errors (503, 502, 422, 500).

    Only a `RequestError` (unknown language, register, mode, feature or model; empty
    text) is a 422 with its message; a database outage is a 503, as for documents and
    QA; anything else unexpected is a 500. Error details never contain request text or
    raw provider messages.
    """
    try:
        return pipeline.translate(request)
    except PipelineConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except OperationalError as exc:
        logger.error("Glossary or memory read failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Glossary or memory unavailable") from exc
    except ModelCallError as exc:
        # Provider error text can echo the request (customer text): log and return only
        # the error type, as the tracer does.
        cause = type(exc.__cause__).__name__ if exc.__cause__ else "unknown"
        logger.error("Model call failed: %s", cause)
        detail = f"Translation back-end failed ({cause})"
        if cause == "AuthenticationError":  # LiteLLM's, whatever the provider
            detail += f". {NO_API_KEY_HINT}"
        raise HTTPException(status_code=502, detail=detail) from exc
    except RequestError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise internal_error(exc, "Translation") from exc


def review_or_http_error(
    memory: WritableTranslationMemoryRepository, decisions: Sequence[ReviewDecision]
) -> list[ReviewOutcome]:
    """Write review decisions to memory, mapping a database outage to HTTP 503.

    Only the error type is logged: database errors can carry the statement's
    parameters, which are the reviewed texts.
    """
    try:
        return write_reviews(memory, decisions)
    except OperationalError as exc:
        logger.error("Translation memory write failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Translation memory unavailable") from exc


@dataclass(frozen=True)
class DocumentOptions:
    """Limits and settings for `POST /translate/document`."""

    limits: DocumentLimits
    concurrency: int
    prefer_docling: bool = True
    ocr: OcrOptions = field(default_factory=OcrOptions)
    window_size: int = 2  # neighbouring blocks with the `window` feature (PAR-174)


def feature_list(features: str | None) -> list[str] | None:
    """A form's comma-separated feature set (`glossary,summary`); None when empty.

    Names are checked by the pipeline: an unknown one is a 422 like an unknown mode.
    """
    names = [name.strip() for name in (features or "").split(",") if name.strip()]
    return names or None


@lru_cache
def get_document_options() -> DocumentOptions:
    settings = get_settings()
    return DocumentOptions(
        limits=DocumentLimits.from_settings(settings),
        concurrency=settings.document_concurrency,
        ocr=OcrOptions(build_ocr_engine(settings), settings.ocr_dpi),
        window_size=settings.window_size,
    )


DocumentOptionsDep = Annotated[DocumentOptions, Depends(get_document_options)]

DOCUMENT_DOMAIN_DESCRIPTION = (
    f"Domain whose glossary, translation memory and register wording apply. Leave the "
    f"field out for `{DEFAULT_DOMAIN}` (the default); send it empty for no domain "
    "(general text: no glossary or memory lookup, neutral register wording)."
)


async def document_domain(
    request: Request,
    domain: Annotated[str | None, Form(description=DOCUMENT_DOMAIN_DESCRIPTION)] = None,
) -> str | None:
    """The domain of a multipart document request: omitted → default, blank → no domain.

    FastAPI turns a blank form field into the parameter's default, so ``domain`` alone
    cannot tell "left out" from "sent empty". The raw form (already parsed and cached
    by Starlette) can; ``domain`` is declared so the field appears in the API docs.
    """
    form = await request.form()
    if "domain" not in form:
        return DEFAULT_DOMAIN
    value = form["domain"]
    return value.strip() or None if isinstance(value, str) else DEFAULT_DOMAIN


DocumentDomainDep = Annotated[str | None, Depends(document_domain)]


def document_or_http_error(
    pipeline: TranslationPipeline,
    options: DocumentOptions,
    data: bytes,
    filename: str,
    request: TranslationRequest,
    *,
    progress: DocumentProgress | None = None,
) -> DocumentTranslation:
    """Translate an uploaded document, mapping errors to HTTP codes.

    415 unsupported type or content, 413 over a limit, 422 unreadable file, scanned
    PDF or image without OCR, or a `RequestError` (language, register, mode, model),
    503 no back-end, database or a failing OCR engine, 500 anything unexpected.
    A block whose model call fails does not fail the request: it is in the report.
    Only error types are logged; no file name or document text. A run stopped through
    ``progress`` (the UI's cancel) raises `DocumentCancelledError` unchanged.
    """
    try:
        return translate_file(
            data,
            filename,
            request,
            pipeline,
            options.limits,
            concurrency=options.concurrency,
            prefer_docling=options.prefer_docling,
            ocr=options.ocr,
            progress=progress,
            window_size=options.window_size,
        )
    except DocumentCancelledError:
        raise  # asked for: not an error, and never a 500
    except UnsupportedDocumentError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc
    except DocumentTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except OcrEngineError as exc:  # installed but failing: a server problem, not the file
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except DocumentSourceError as exc:  # unreadable, or no text layer
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except PipelineConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except OperationalError as exc:
        logger.error("Glossary or memory read failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Glossary or memory unavailable") from exc
    except RequestError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise internal_error(exc, "Document translation") from exc


@lru_cache
def get_media_options() -> MediaOptions:
    """Limits and the transcriber for audio and video (loads no model until it is used)."""
    settings = get_settings()
    return MediaOptions.from_settings(settings, build_transcriber(settings))


MediaOptionsDep = Annotated[MediaOptions, Depends(get_media_options)]


def media_or_http_error(
    pipeline: TranslationPipeline,
    options: MediaOptions,
    path: Path,
    request: TranslationRequest,
    *,
    subtitle_format: SubtitleFormat,
    progress: MediaProgress | None = None,
) -> MediaTranslation:
    """Transcribe and translate a recording, mapping errors to HTTP codes.

    415 unsupported type, 413 over the size or length limit, 503 when this server cannot
    transcribe (`audio` extra or speech model missing, a video and no ffmpeg) or has no
    back-end or database, 422 unreadable audio, no speech or a `RequestError`, 500
    anything unexpected. Each `MediaSourceError` subclass is caught before the base
    class, which means unreadable audio. A cue whose model call fails does not fail the
    request: it keeps its source text with a warning. Only error types are logged. A run
    stopped through ``progress`` (the UI's cancel) raises `CaptionsCancelledError` unchanged.
    """
    try:
        return translate_media(
            path,
            request,
            pipeline,
            options,
            subtitle_format=subtitle_format,
            progress=progress,
        )
    except CaptionsCancelledError:
        raise  # asked for: not an error, and never a 500
    except UnsupportedMediaError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc
    except (MediaTooLargeError, RecordingTooLongError) as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except (TranscriberUnavailableError, FfmpegMissingError) as exc:
        # Includes SpeechModelMissingError: a server set-up problem, not the file.
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except NoSpeechError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except MediaSourceError as exc:  # unreadable audio, after every subclass above
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except PipelineConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except OperationalError as exc:
        logger.error("Glossary or memory read failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Glossary or memory unavailable") from exc
    except RequestError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise internal_error(exc, "Media translation") from exc


@lru_cache
def get_glossary() -> GlossaryRepository:
    """The glossary `POST /qa` checks against: Postgres, the same back-end `/translate` uses."""
    return build_glossary(None)


GlossaryDep = Annotated[GlossaryRepository, Depends(get_glossary)]

# Pairs per `POST /qa` request.
MAX_QA_PAIRS = 500


def qa_or_http_error(
    glossary: GlossaryRepository, requests: Sequence[TerminologyQaRequest], *, batch: bool
) -> list[PairReport]:
    """Check pairs against the glossary: unknown language 422, outage 503, anything else 500.

    A batch's 422 names the pair by its index. Only the error type of a database
    failure is logged; no pair text reaches a log or an error detail.
    """
    checker = TerminologyChecker(glossary)
    reports: list[PairReport] = []
    try:
        for index, request in enumerate(requests):
            try:
                reports.append(checker.check(request))
            except RequestError as exc:  # unknown language
                where = f"pairs[{index}]: " if batch else ""
                raise HTTPException(status_code=422, detail=f"{where}{exc}") from exc
    except HTTPException:
        raise
    except OperationalError as exc:
        logger.error("Glossary read failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Glossary unavailable") from exc
    except Exception as exc:
        raise internal_error(exc, "Terminology QA") from exc
    return reports


# Characters per text (source, translation, reference) of a `POST /score` request: the
# whole text goes to the critic in one call.
MAX_SCORE_CHARS = 20_000


class ScoreInputTooLongError(RequestError):
    """A text of a scoring request is longer than `MAX_SCORE_CHARS`."""


@lru_cache
def get_scorer() -> Scorer:
    """One scorer per process, tracing through the pipeline's tracer (flushed at shutdown)."""
    return build_scorer(get_settings(), tracer=get_pipeline().tracer)


ScorerDep = Annotated[Scorer, Depends(get_scorer)]


@lru_cache
def get_scorecard_repository() -> ScorecardRepository:
    """Where `POST /score` keeps scorecards: Postgres, scores and metadata only (PAR-189)."""
    return PostgresScorecardRepository(get_engine())


ScorecardRepositoryDep = Annotated[ScorecardRepository, Depends(get_scorecard_repository)]


def score_or_http_error(
    scorer: Scorer, repository: ScorecardRepository, request: ScoringRequest
) -> ScoreResponse:
    """Score and store: request error 422, database or back-end failure 503, else 500.

    The stored row has scores, gate results and error metadata only; spans and
    explanations are in the response. Only error types are logged, never request text.
    """
    try:
        for name in ("source_text", "translation_text", "reference_text"):
            text = getattr(request, name)
            if text is not None and len(text) > MAX_SCORE_CHARS:
                raise ScoreInputTooLongError(f"{name} is longer than {MAX_SCORE_CHARS} characters")
        card = scorer.score(request)
        scorecard_id = repository.save(card)
    except RequestError as exc:  # unknown language, too long
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OperationalError as exc:
        logger.error("Scoring database failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Scoring database unavailable") from exc
    except ModelCallError as exc:
        cause = type(exc.__cause__).__name__ if exc.__cause__ else "unknown"
        logger.error("Scoring model call failed: %s", cause)
        raise HTTPException(
            status_code=503, detail=f"Scoring back-end unavailable ({cause})"
        ) from exc
    except Exception as exc:
        raise internal_error(exc, "Scoring") from exc
    return ScoreResponse(id=scorecard_id, scorecard=card)


@lru_cache
def get_run_store() -> RunStore:
    """Finished eval runs: committed write-ups (`results/...`) and local runs (`runs/...`)."""
    settings = get_settings()
    return RunStore({"results": settings.results_dir, "runs": settings.runs_dir})


RunStoreDep = Annotated[RunStore, Depends(get_run_store)]


def run_or_http_error[T](read: Callable[[], T]) -> T:
    """Read from the run store, mapping an unknown run or item (or missing results) to 404."""
    try:
        return read()
    except RunNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
