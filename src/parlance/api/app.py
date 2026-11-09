"""HTTP API. Same request/result models and pipeline as the CLI.

Run: ``uv run uvicorn parlance.api.app:app --reload``
"""

import logging
from typing import Annotated

from fastapi import FastAPI, Query
from pydantic import BaseModel, Field

from parlance import __version__
from parlance.api.dependencies import (
    MAX_QA_PAIRS,
    MAX_REVIEW_SEGMENTS,
    GlossaryDep,
    PipelineDep,
    ReviewMemoryDep,
    RunStoreDep,
    get_glossary,
    get_pipeline,
    get_review_memory,
    get_run_store,
    qa_or_http_error,
    review_or_http_error,
    run_or_http_error,
    translate_or_http_error,
)
from parlance.eval.runs import ItemDetail, ItemPage, RunDetail, RunInfo
from parlance.models import ReviewDecision, ReviewOutcome, TranslationRequest, TranslationResult
from parlance.profiles import available_languages
from parlance.terminology_qa import PairReport, TerminologyQaRequest
from parlance.terminology_qa.summary import BatchSummary, summarize
from parlance.ui import routes as ui_routes

# Re-exported: tests override these dependencies through this module.
__all__ = [
    "MAX_QA_PAIRS",
    "MAX_REVIEW_SEGMENTS",
    "app",
    "get_glossary",
    "get_pipeline",
    "get_review_memory",
    "get_run_store",
]

logger = logging.getLogger(__name__)

app = FastAPI(
    title="Parlance",
    version=__version__,
    description="Context-aware translation for regulated industries.",
)
app.mount(ui_routes.STATIC_URL, ui_routes.static_files, name="ui_static")
app.include_router(ui_routes.router)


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
    results = review_or_http_error(memory, request.segments)
    statuses = [r.status for r in results]
    return ReviewResponse(
        results=results,
        written=statuses.count("written"),
        updated=statuses.count("updated"),
        rejected=statuses.count("rejected"),
    )


class QaBatchRequest(BaseModel):
    """Several existing translations to check in one request."""

    pairs: list[TerminologyQaRequest] = Field(min_length=1, max_length=MAX_QA_PAIRS)


class QaBatchResponse(BaseModel):
    """One report per pair, in order, plus the batch summary (as `parlance qa --file`)."""

    results: list[PairReport]
    summary: BatchSummary


@app.post("/qa", response_model=PairReport | QaBatchResponse)
def terminology_qa(
    request: TerminologyQaRequest | QaBatchRequest, glossary: GlossaryDep
) -> PairReport | QaBatchResponse:
    """Check existing translations against the approved glossary. No model call.

    Send one pair (`source_text`, `target_text`, `source_lang`, `target_lang`,
    `domain`) for its report, or `{"pairs": [...]}` (up to 500) for a report per
    pair plus a summary. Same check as `parlance qa`: per glossary term found in
    the source, whether the target uses the approved term and any forbidden
    variant it uses instead.
    """
    if isinstance(request, QaBatchRequest):
        results = qa_or_http_error(glossary, request.pairs, batch=True)
        return QaBatchResponse(results=results, summary=summarize(results))
    return qa_or_http_error(glossary, [request], batch=False)[0]


# Eval results (PAR-102): read-only views of finished runs. Nothing here starts a run.
# The item routes come first: `{run_id:path}` would otherwise swallow `/items`.


@app.get("/runs", response_model=list[RunInfo])
def list_runs(store: RunStoreDep) -> list[RunInfo]:
    """Finished eval runs, newest first, with each test set's review status."""
    return store.list_runs()


@app.get("/runs/{run_id:path}/items/{item_id}", response_model=ItemDetail)
def run_item(run_id: str, item_id: str, store: RunStoreDep) -> ItemDetail:
    """One test item: source, reference and every mode's output with its sentence chrF."""
    return run_or_http_error(lambda: store.get_item(run_id, item_id))


@app.get("/runs/{run_id:path}/items", response_model=ItemPage)
def run_items(
    run_id: str,
    store: RunStoreDep,
    pair: str | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> ItemPage:
    """A page of a run's test items (404 when the run has no results.jsonl)."""
    return run_or_http_error(lambda: store.list_items(run_id, pair, offset, limit))


@app.get("/runs/{run_id:path}", response_model=RunDetail)
def run_detail(run_id: str, store: RunStoreDep) -> RunDetail:
    """Scores per mode, differences with intervals, feature contributions, cost and tokens."""
    return run_or_http_error(lambda: store.get_run(run_id))
