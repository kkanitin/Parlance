"""Back-ends and request handling shared by the JSON endpoints and the UI (ADR 0009).

A UI route calls the same dependency and function as its JSON endpoint, so the
two cannot drift: tests that override `get_pipeline` cover both.
"""

import logging
from collections.abc import Callable, Sequence
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException
from sqlalchemy.exc import OperationalError

from parlance.config import get_settings
from parlance.eval.runs import RunNotFoundError, RunStore
from parlance.glossary.repository import GlossaryRepository
from parlance.models import ReviewDecision, ReviewOutcome, TranslationRequest, TranslationResult
from parlance.pipeline.factory import build_glossary, build_pipeline, build_writable_memory
from parlance.pipeline.runner import ModelCallError, PipelineConfigError, TranslationPipeline
from parlance.terminology_qa import PairReport, TerminologyChecker, TerminologyQaRequest
from parlance.translation_memory.repository import WritableTranslationMemoryRepository
from parlance.translation_memory.review import write_reviews

logger = logging.getLogger(__name__)


@lru_cache
def get_pipeline() -> TranslationPipeline:
    """One pipeline per process; Google is enabled only when a key is configured."""
    settings = get_settings()
    return build_pipeline(settings, with_google=bool(settings.google_translate_api_key))


PipelineDep = Annotated[TranslationPipeline, Depends(get_pipeline)]


@lru_cache
def get_review_memory() -> WritableTranslationMemoryRepository:
    """The Postgres translation memory that `POST /review` writes to (and translate reads)."""
    return build_writable_memory(get_settings())


ReviewMemoryDep = Annotated[WritableTranslationMemoryRepository, Depends(get_review_memory)]

# Segments per `POST /review` request, and per batch loaded into the review page.
MAX_REVIEW_SEGMENTS = 500


def translate_or_http_error(
    pipeline: TranslationPipeline, request: TranslationRequest
) -> TranslationResult:
    """Translate, mapping pipeline errors to HTTP errors (503, 502, 422).

    Error details never contain request text or raw provider messages.
    """
    try:
        return pipeline.translate(request)
    except PipelineConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ModelCallError as exc:
        # Provider error text can echo the request (customer text): log and return only
        # the error type, as the tracer does.
        cause = type(exc.__cause__).__name__ if exc.__cause__ else "unknown"
        logger.error("Model call failed: %s", cause)
        raise HTTPException(
            status_code=502, detail=f"Translation back-end failed ({cause})"
        ) from exc
    except ValueError as exc:  # unknown language, bad register, empty text
        raise HTTPException(status_code=422, detail=str(exc)) from exc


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
    """Check pairs against the glossary, mapping an unknown language to 422 and an outage to 503.

    A batch's 422 names the pair by its index. Only the error type of a database
    failure is logged; no pair text reaches a log or an error detail.
    """
    checker = TerminologyChecker(glossary)
    reports: list[PairReport] = []
    try:
        for index, request in enumerate(requests):
            try:
                reports.append(checker.check(request))
            except ValueError as exc:  # unknown language
                where = f"pairs[{index}]: " if batch else ""
                raise HTTPException(status_code=422, detail=f"{where}{exc}") from exc
    except OperationalError as exc:
        logger.error("Glossary read failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Glossary unavailable") from exc
    return reports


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
