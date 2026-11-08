"""HTTP API. Same request/result models and pipeline as the CLI.

Run: ``uv run uvicorn parlance.api.app:app --reload``
"""

import logging

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.exc import OperationalError

from parlance import __version__
from parlance.api.dependencies import (
    PipelineDep,
    ReviewMemoryDep,
    get_pipeline,
    get_review_memory,
    translate_or_http_error,
)
from parlance.models import ReviewDecision, ReviewOutcome, TranslationRequest, TranslationResult
from parlance.profiles import available_languages
from parlance.translation_memory.review import write_reviews
from parlance.ui import routes as ui_routes

# Re-exported: tests override these dependencies through this module.
__all__ = ["app", "get_pipeline", "get_review_memory"]

logger = logging.getLogger(__name__)

app = FastAPI(
    title="Parlance",
    version=__version__,
    description="Context-aware translation for regulated industries.",
)
app.mount(ui_routes.STATIC_URL, ui_routes.static_files, name="ui_static")
app.include_router(ui_routes.router)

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
    return translate_or_http_error(pipeline, request)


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
