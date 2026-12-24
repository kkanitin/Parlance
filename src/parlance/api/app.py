"""HTTP API. Same request/result models and pipeline as the CLI.

Run: ``uv run uvicorn parlance.api.app:app --reload``
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import FastAPI, File, Form, Query, Request, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.types import Scope

from parlance import __version__
from parlance.api.dependencies import (
    MAX_QA_PAIRS,
    MAX_REVIEW_SEGMENTS,
    MAX_SCORE_CHARS,
    DocumentDomainDep,
    DocumentOptionsDep,
    GlossaryDep,
    PipelineDep,
    ReviewMemoryDep,
    RunStoreDep,
    ScorecardRepositoryDep,
    ScorerDep,
    document_or_http_error,
    feature_list,
    get_document_options,
    get_glossary,
    get_media_options,
    get_pipeline,
    get_review_memory,
    get_run_store,
    get_scorecard_repository,
    get_scorer,
    qa_or_http_error,
    review_or_http_error,
    run_or_http_error,
    score_or_http_error,
    translate_or_http_error,
)
from parlance.api.toggles import Toggle, ToggleMiddleware
from parlance.api.upload_limit import UploadLimitMiddleware
from parlance.db import get_engine
from parlance.documents.service import DOCX_MEDIA_TYPE
from parlance.eval.runs import ItemDetail, ItemPage, RunDetail, RunInfo
from parlance.models import (
    LanguageTag,
    Mode,
    ReviewDecision,
    ReviewOutcome,
    TranslationRequest,
    TranslationResult,
)
from parlance.otel_tracer import instrument_api
from parlance.pipeline.runner import TranslationPipeline
from parlance.profiles import available_languages, get_profile
from parlance.scoring.models import ScoreResponse, ScoringRequest
from parlance.terminology_qa import PairReport, TerminologyQaRequest
from parlance.terminology_qa.summary import BatchSummary, summarize
from parlance.ui import media as ui_media
from parlance.ui import routes as ui_routes
from parlance.ui.common import error as ui_error
from parlance.ui.common import method_off as ui_method_off
from parlance.ui.document_store import get_document_jobs
from parlance.ui.media_store import get_media_jobs

# Re-exported: tests override these dependencies through this module.
__all__ = [
    "MAX_QA_PAIRS",
    "MAX_REVIEW_SEGMENTS",
    "MAX_SCORE_CHARS",
    "app",
    "get_document_options",
    "get_glossary",
    "get_media_options",
    "get_pipeline",
    "get_review_memory",
    "get_run_store",
    "get_scorecard_repository",
    "get_scorer",
]

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Build the pipeline at start-up and release its resources at shutdown (PAR-142).

    A configuration error (one Langfuse key, a missing extra or prompt file) then stops
    the server at start instead of failing the first request. Nothing here connects to
    the database or an LLM: connections stay lazy. `app.dependency_overrides` is
    honoured, so a test can run the lifespan with a fake pipeline.
    """
    build = app.dependency_overrides.get(get_pipeline, get_pipeline)
    try:
        pipeline: TranslationPipeline = await run_in_threadpool(build)
    except Exception as exc:
        # Configuration errors carry no request text, so the message is safe to log.
        logger.error("Parlance could not start: %s: %s", type(exc).__name__, exc)
        raise
    try:
        yield
    finally:
        # Documents still translating in the UI stop before their next paid call (PAR-151).
        if get_document_jobs.cache_info().currsize:
            get_document_jobs().cancel_all()
        if get_media_jobs.cache_info().currsize:  # recordings too (PAR-153)
            get_media_jobs().cancel_all()
        pipeline.flush_traces()
        if get_engine.cache_info().currsize:  # never build an engine just to dispose it
            get_engine().dispose()


app = FastAPI(
    title="Parlance",
    version=__version__,
    description="Context-aware translation for regulated industries.",
    lifespan=lifespan,
)
# OpenTelemetry server spans (PAR-216); nothing unless an OTLP endpoint is set.
instrument_api(app)
app.mount(ui_routes.STATIC_URL, ui_routes.static_files, name="ui_static")
app.include_router(ui_routes.router)

# Routes that take a file upload (PAR-143). Audio and video have their own limit,
# `PARLANCE_MEDIA_MAX_MB` (PAR-152); every other upload has `PARLANCE_DOCUMENT_MAX_MB`.
MEDIA_UPLOAD_PATHS = frozenset({ui_media.PAGE_URL})
UPLOAD_PATHS = (
    "/translate/document",
    "/ui/translate/document",
    "/ui/qa/batch",
    "/ui/review/load",
    *sorted(MEDIA_UPLOAD_PATHS),
)


def _upload_max_bytes(path: str) -> int:
    if path in MEDIA_UPLOAD_PATHS:
        media = app.dependency_overrides.get(get_media_options, get_media_options)()
        return int(media.limits.max_bytes)
    options = app.dependency_overrides.get(get_document_options, get_document_options)()
    return int(options.limits.max_bytes)


def _refuse_upload(scope: Scope, status_code: int, message: str) -> Response:
    """The UI gets its error panel (htmx swaps it in); the JSON API gets a `detail`."""
    if scope["path"].startswith("/ui/"):
        return ui_error(Request(scope), status_code, "The file was not accepted", message)
    return JSONResponse({"detail": message}, status_code=status_code)


app.add_middleware(
    UploadLimitMiddleware,
    paths=UPLOAD_PATHS,
    max_bytes=_upload_max_bytes,
    refuse=_refuse_upload,
)


def _refuse_turned_off(scope: Scope, toggle: Toggle) -> Response:
    """The UI gets a readable page or panel; the JSON API gets a `detail`."""
    if scope["path"].startswith("/ui/"):
        return ui_method_off(Request(scope), toggle.method, toggle.setting)
    detail = f"{toggle.method} is turned off on this server ({toggle.setting})"
    return JSONResponse({"detail": detail}, status_code=404)


# Added last, so it runs first: a method that is off answers 404, not an upload error.
app.add_middleware(ToggleMiddleware, refuse=_refuse_turned_off)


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


# Failed blocks listed in the report header; the full list is in the CLI's report file.
MAX_HEADER_FAILED_BLOCKS = 100


@app.post(
    "/translate/document",
    response_class=Response,
    responses={
        200: {
            "content": {DOCX_MEDIA_TYPE: {}},
            "description": "The translated DOCX. The `X-Parlance-Report` header holds the "
            "report as JSON (no document text; at most "
            f"{MAX_HEADER_FAILED_BLOCKS} failed blocks listed).",
        },
        404: {"description": "Document translation is turned off on this server"},
        413: {"description": "Over the size, page or block limit"},
        415: {"description": "Not a DOCX, PDF, PNG or JPEG"},
        422: {"description": "Unreadable or scanned file, or a bad language, register or model"},
    },
)
def translate_document_file(
    *,
    pipeline: PipelineDep,
    options: DocumentOptionsDep,
    file: Annotated[UploadFile, File(description="DOCX, PDF, PNG or JPEG to translate")],
    source_lang: Annotated[LanguageTag, Form()],
    target_lang: Annotated[LanguageTag, Form()],
    mode: Annotated[Mode, Form()] = Mode.DOCUMENT,
    domain: DocumentDomainDep,
    register_id: Annotated[str | None, Form(alias="register")] = None,
    model: Annotated[str | None, Form()] = None,
    features: Annotated[
        str | None,
        Form(
            description="Comma-separated feature set instead of `mode`, e.g. "
            "`domain,glossary,register,context,memory,summary,defined_terms,window` "
            "(document context, PAR-155; `window` translates blocks one at a time)."
        ),
    ] = None,
) -> Response:
    """Translate a DOCX, PDF or page image; the response is a DOCX that keeps the layout.

    A DOCX keeps its styles, numbering, tables, headers and footers; a PDF is rebuilt
    from its structure; scanned pages and PNG/JPEG images are read by OCR (when the
    `ocr` extra is installed). A block whose model call fails stays in the source language
    and is listed in the report. Mode defaults to `document`: `full` plus a summary of the
    document and the neighbouring blocks with their translations so far, so blocks are
    translated one at a time (ADR 0013); `full` uses the headings and the previous block
    only. Leave `domain` out for `insurance`; send it empty
    for no domain (no glossary or memory lookup, neutral register wording).
    """
    data = file.file.read(options.limits.max_bytes + 1)  # one byte over: "too large"
    request = TranslationRequest(
        text="",
        source_lang=source_lang,
        target_lang=target_lang,
        domain=domain,
        register_id=register_id,
        mode=mode,
        features=feature_list(features),
        model=model or None,
    )
    result = document_or_http_error(pipeline, options, data, file.filename or "", request)
    report = result.report.model_copy(
        update={"failed_blocks": result.report.failed_blocks[:MAX_HEADER_FAILED_BLOCKS]}
    )
    # The profile's own code (`th`), never the form value: nothing from the request
    # goes into a header.
    code = get_profile(target_lang).code
    return Response(
        content=result.docx,
        media_type=DOCX_MEDIA_TYPE,
        headers={
            "Content-Disposition": f'attachment; filename="translated.{code}.docx"',
            "X-Parlance-Report": report.model_dump_json(),
        },
    )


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


@app.post("/score", response_model=ScoreResponse)
def score(
    request: ScoringRequest, scorer: ScorerDep, repository: ScorecardRepositoryDep
) -> ScoreResponse:
    """Score an existing translation (PAR-188): a scorecard per segment and document.

    Send `source_text`, `translation_text`, the languages and optionally a
    `reference_text`, a `domain` and an inline `glossary`. Layers: hard gates (facts,
    dates, identifiers, omission, negation, formatting; a failure caps the score),
    terminology, an automatic metric (COMET or chrF) and an MQM score from an LLM judge,
    combined with fixed weights. Measures only: nothing is translated or tuned. The
    stored scorecard keeps scores and error metadata only; spans and explanations are in
    this response alone. One critic call per request; each text up to 20,000 characters.
    """
    return score_or_http_error(scorer, repository, request)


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
