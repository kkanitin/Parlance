"""HTTP API. Same request/result models and pipeline as the CLI.

Run: ``uv run uvicorn parlance.api.app:app --reload``
"""

import logging
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.exc import OperationalError

from parlance import __version__
from parlance.config import get_settings
from parlance.models import ReviewDecision, ReviewOutcome, TranslationRequest, TranslationResult
from parlance.pipeline.factory import build_pipeline, build_writable_memory
from parlance.pipeline.runner import ModelCallError, PipelineConfigError, TranslationPipeline
from parlance.profiles import available_languages
from parlance.translation_memory.repository import WritableTranslationMemoryRepository
from parlance.translation_memory.review import write_reviews
from parlance.ui import routes as ui_routes

logger = logging.getLogger(__name__)

app = FastAPI(
    title="Parlance",
    version=__version__,
    description="Context-aware translation for regulated industries.",
)
app.mount(ui_routes.STATIC_URL, ui_routes.static_files, name="ui_static")
app.include_router(ui_routes.router)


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

MAX_REVIEW_SEGMENTS = 500


class ReviewRequest(BaseModel):
    """Review decisions for one or more segments."""

    segments: list[ReviewDecision] = Field(min_length=1, max_length=MAX_REVIEW_SEGMENTS)


class ReviewResponse(BaseModel):
    """One outcome per submitted segment, in order, plus counts."""

    results: list[ReviewOutcome]
    written: int
    updated: int
    rejected: int


@app.get("/health")
def health() -> dict[str, object]:
    """Liveness plus the languages this deployment can handle."""
    return {"status": "ok", "version": __version__, "languages": available_languages()}


@app.post("/translate", response_model=TranslationResult)
def translate(request: TranslationRequest, pipeline: PipelineDep) -> TranslationResult:
    """Translate text and report model, latency, tokens, cost and terminology hits.

    Sync on purpose: FastAPI runs it in a worker thread, and the LLM client is sync.
    """
    try:
        return pipeline.translate(request)
    except PipelineConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ModelCallError as exc:
        # Provider error text can echo request details; keep it in server logs only.
        logger.error("Model call failed: %s", exc)
        cause = type(exc.__cause__).__name__ if exc.__cause__ else "unknown"
        raise HTTPException(
            status_code=502, detail=f"Translation back-end failed ({cause})"
        ) from exc
    except ValueError as exc:  # unknown language, bad register, empty text
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/review", response_model=ReviewResponse)
def review(request: ReviewRequest, memory: ReviewMemoryDep) -> ReviewResponse:
    """Approve or correct translated segments; valid ones are written to translation memory.

    Same validation and write path as ``parlance review``. A rejected segment does
    not stop the others; its result says why. A later ``POST /translate`` with
    memory on retrieves the reviewed translation as an example.
    """
    try:
        results = write_reviews(memory, request.segments)
    except OperationalError as exc:
        logger.error("Translation memory write failed: %s", exc)
        raise HTTPException(status_code=503, detail="Translation memory unavailable") from exc
    statuses = [r.status for r in results]
    return ReviewResponse(
        results=results,
        written=statuses.count("written"),
        updated=statuses.count("updated"),
        rejected=statuses.count("rejected"),
    )
