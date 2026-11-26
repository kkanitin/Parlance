"""Review page (PAR-100): step through a reviewed sheet, approve or correct each segment.

A batch is a sheet in the `parlance review import` format (CSV or JSONL with
`source_text`, `machine_output`, optional `target_text`, languages, domain,
request id), read with the same reader. The page keeps no server-side state:
the batch, with each segment's outcome so far, travels in the form as JSON.
Every decision goes through `review_or_http_error` → `write_reviews`, the path
`POST /review` uses, so validation (e.g. "approve keeps the machine output") is
the API's, not the page's. The reviewer named on the page is recorded on every
decision; a sheet's `reviewer` and `action` columns are ignored, since the
person clicking is the one deciding. Each segment shows the numbers, amounts, IDs and
dates its machine output does not carry over (the fact check, PAR-162), worked out
again for every view rather than stored in the batch.
"""

import logging
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ValidationError

from parlance.api.dependencies import MAX_REVIEW_SEGMENTS, ReviewMemoryDep, review_or_http_error
from parlance.domains import DEFAULT_DOMAIN
from parlance.fact_check import FactIssue, check_facts
from parlance.models import ReviewDecision
from parlance.profiles import UnknownLanguageError, get_profile
from parlance.translation_memory.review_file import ReviewFileError, read_sheet_rows
from parlance.ui.common import (
    PAIRS,
    UNEXPECTED_ERROR,
    error,
    split_pair,
    templates,
)

logger = logging.getLogger(__name__)

router = APIRouter(include_in_schema=False)

SegmentStatus = Literal["pending", "approved", "corrected", "skipped"]


class BatchSegment(BaseModel):
    """One segment to review, as read from the sheet, plus what the reviewer did."""

    line: int  # line in the sheet, for messages
    source_text: str
    machine_output: str = ""
    target_text: str = ""  # what the editable target starts with
    source_lang: str
    target_lang: str
    source_locale: str | None = None
    target_locale: str | None = None
    domain: str
    request_id: str | None = None
    status: SegmentStatus = "pending"
    replaced_earlier_review: bool = False


class ReviewBatch(BaseModel):
    """The whole batch; serialized into the page between steps."""

    name: str
    reviewer: str
    segments: list[BatchSegment]

    def count(self, status: SegmentStatus) -> int:
        return sum(1 for segment in self.segments if segment.status == status)

    def next_pending(self, after: int) -> int | None:
        """The next undecided segment after ``after``, wrapping round; None when all done."""
        order = [*range(after + 1, len(self.segments)), *range(after + 1)]
        return next((i for i in order if self.segments[i].status == "pending"), None)


@router.get("/ui/review", response_class=HTMLResponse)
def review_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "review.html",
        {
            "page": "review",
            "pairs": PAIRS,
            "default_domain": DEFAULT_DOMAIN,
            "max_segments": MAX_REVIEW_SEGMENTS,
        },
    )


@router.post("/ui/review/load", response_class=HTMLResponse)
async def load_batch(
    request: Request,
    *,
    sheet: Annotated[UploadFile, Form()],
    reviewer: Annotated[str, Form()] = "",
    pair: Annotated[str, Form()] = "en-th",
    domain: Annotated[str, Form()] = DEFAULT_DOMAIN,
) -> HTMLResponse:
    """Read an uploaded sheet and show its first segment."""
    reviewer = " ".join(reviewer.split())
    if not reviewer:
        return _error(request, 422, "Enter your name as the reviewer before loading a sheet.")
    name = sheet.filename or "sheet"
    try:
        text = (await sheet.read()).decode("utf-8-sig")
    except UnicodeDecodeError:
        return _error(
            request,
            422,
            f"{name} is not UTF-8 text. In Excel, save it as “CSV UTF-8 (Comma delimited)”.",
        )
    try:
        rows = read_sheet_rows(name, text)
    except ReviewFileError as exc:
        return _error(request, 422, str(exc))

    source_lang, target_lang = split_pair(pair)
    defaults = {
        "source_lang": source_lang,
        "target_lang": target_lang,
        "domain": " ".join(domain.split()) or DEFAULT_DOMAIN,
    }
    segments: list[BatchSegment] = []
    problems: list[str] = []
    for line, row in rows:
        if isinstance(row, str):
            problems.append(f"line {line}: {row}")
            continue
        segment = _segment(line, row, defaults)
        if segment is None:
            problems.append(f"line {line}: no source_text, left out")
        else:
            segments.append(segment)
    if not segments:
        return _error(request, 422, f"{name} has no segments to review.")
    if len(segments) > MAX_REVIEW_SEGMENTS:
        return _error(
            request,
            422,
            f"{name} has {len(segments)} segments; load at most {MAX_REVIEW_SEGMENTS} at a time.",
        )
    batch = ReviewBatch(name=name, reviewer=reviewer, segments=segments)
    return _segment_view(request, batch, 0, problems=problems)


def _text(value: Any) -> str:
    return "" if value is None else " ".join(str(value).split())


def _segment(line: int, row: dict[str, Any], defaults: dict[str, str]) -> BatchSegment | None:
    source_text = _text(row.get("source_text"))
    if not source_text:
        return None
    machine_output = _text(row.get("machine_output"))
    return BatchSegment(
        line=line,
        source_text=source_text,
        machine_output=machine_output,
        target_text=_text(row.get("target_text")) or machine_output,
        source_lang=_text(row.get("source_lang")) or defaults["source_lang"],
        target_lang=_text(row.get("target_lang")) or defaults["target_lang"],
        source_locale=_text(row.get("source_locale")) or None,
        target_locale=_text(row.get("target_locale")) or None,
        domain=_text(row.get("domain")) or defaults["domain"],
        request_id=_text(row.get("request_id")) or None,
    )


class StepForm(BaseModel):
    """What every step posts back: the batch so far and the segment on screen."""

    batch: str
    index: int
    target_text: str = ""


class DecisionForm(StepForm):
    action: Literal["approve", "correct"]


@router.post("/ui/review/decide", response_class=HTMLResponse)
def decide(
    request: Request, memory: ReviewMemoryDep, form: Annotated[DecisionForm, Form()]
) -> HTMLResponse:
    """Write one approve/correct decision to memory, then show the next segment."""
    batch = _batch(form)
    if batch is None:
        return _damaged(request)
    segment = batch.segments[form.index]
    decision = ReviewDecision(
        action=form.action,
        source_text=segment.source_text,
        target_text=form.target_text,
        machine_output=segment.machine_output or None,
        source_lang=segment.source_lang,
        target_lang=segment.target_lang,
        source_locale=segment.source_locale,
        target_locale=segment.target_locale,
        domain=segment.domain,
        reviewer=batch.reviewer,
        request_id=segment.request_id,
    )
    try:
        [outcome] = review_or_http_error(memory, [decision])
    except HTTPException as exc:
        return _error(request, exc.status_code, str(exc.detail))
    except Exception as exc:
        logger.error("UI review write failed: %s", type(exc).__name__)
        return _error(request, 500, UNEXPECTED_ERROR)
    if outcome.status == "rejected":
        return _segment_view(
            request,
            batch,
            form.index,
            rejected=outcome.reason,
            target_text=form.target_text,
            status_code=422,
        )
    segment.status = outcome.action or ("approved" if form.action == "approve" else "corrected")
    segment.replaced_earlier_review = outcome.status == "updated"
    return _next(request, batch, form.index)


@router.post("/ui/review/skip", response_class=HTMLResponse)
def skip(request: Request, form: Annotated[StepForm, Form()]) -> HTMLResponse:
    """Leave a segment out: nothing is written for it."""
    batch = _batch(form)
    if batch is None:
        return _damaged(request)
    batch.segments[form.index].status = "skipped"
    return _next(request, batch, form.index)


def _batch(form: StepForm) -> ReviewBatch | None:
    try:
        batch = ReviewBatch.model_validate_json(form.batch)
    except ValidationError:
        return None
    return batch if 0 <= form.index < len(batch.segments) else None


def _next(request: Request, batch: ReviewBatch, index: int) -> HTMLResponse:
    following = batch.next_pending(index)
    if following is None:
        return templates.TemplateResponse(
            request,
            "_review_summary.html",
            {
                "batch": batch,
                "approved": batch.count("approved"),
                "corrected": batch.count("corrected"),
                "skipped": batch.count("skipped"),
                "replaced": sum(1 for s in batch.segments if s.replaced_earlier_review),
            },
        )
    return _segment_view(request, batch, following)


def _segment_view(
    request: Request,
    batch: ReviewBatch,
    index: int,
    *,
    problems: list[str] | None = None,
    rejected: str | None = None,
    target_text: str | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    segment = batch.segments[index]
    return templates.TemplateResponse(
        request,
        "_review_segment.html",
        {
            "batch": batch,
            "batch_json": batch.model_dump_json(),
            "index": index,
            "segment": segment,
            "target_text": segment.target_text if target_text is None else target_text,
            "decided": len(batch.segments) - batch.count("pending"),
            "approved": batch.count("approved"),
            "corrected": batch.count("corrected"),
            "skipped": batch.count("skipped"),
            "problems": problems or [],
            "rejected": rejected,
            "fact_issues": _fact_issues(segment),
        },
        status_code=status_code,
    )


def _fact_issues(segment: BatchSegment) -> list[FactIssue]:
    """What the machine output gets wrong in numbers, amounts, IDs and dates.

    Nothing without a machine output, or for a language with no profile (the decision
    itself reports that; the page must still show the segment).
    """
    if not segment.machine_output:
        return []
    try:
        source = get_profile(segment.source_lang)
        target = get_profile(segment.target_lang)
    except UnknownLanguageError:
        return []
    return check_facts(segment.source_text, segment.machine_output, source, target).issues


def _damaged(request: Request) -> HTMLResponse:
    return _error(request, 422, "The review batch could not be read. Load the sheet again.")


def _error(request: Request, status_code: int, message: str) -> HTMLResponse:
    title = (
        "Translation memory is not available"
        if status_code == 503
        else "The review could not be saved"
        if status_code == 500
        else "Check the review"
    )
    return error(request, status_code, title, message)
