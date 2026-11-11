"""Terminology QA page (PAR-101): check existing translations against the glossary.

Same check as `POST /qa`: one pair from the form, or a batch file read with the
reader `parlance qa --file` uses (`read_pairs_text`), both through
`qa_or_http_error`. Highlights come from `ui.highlight`. The batch view shows the
summary and only the pairs with a missing or wrong term.

The batch report is a CSV download, one row per glossary term found. Nothing is
kept on the server: the batch view's download form carries each pair's report
rows as JSON in its own hidden field (so no field nears Starlette's 1 MB part
limit), and `POST /ui/qa/report` turns them into the file.
"""

import csv
import io
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, TypeAdapter, ValidationError
from starlette.concurrency import run_in_threadpool

from parlance.api.dependencies import MAX_QA_PAIRS, GlossaryDep, qa_or_http_error
from parlance.domains import DEFAULT_DOMAIN
from parlance.profiles import get_profile
from parlance.terminology_qa.batch_file import PairFileError, read_pairs_text
from parlance.terminology_qa.check import PairReport, TermFinding, TerminologyQaRequest
from parlance.terminology_qa.summary import summarize
from parlance.ui.common import (
    PAIRS,
    UNEXPECTED_ERROR,
    error,
    split_pair,
    templates,
)
from parlance.ui.highlight import STATUS_LABELS, Mark, MarkedPair, finding_mark, mark_pair

logger = logging.getLogger(__name__)

router = APIRouter(include_in_schema=False)

ERROR_TITLES = {
    422: "Check the input",
    500: "The check failed",
    503: "The glossary is not available",
}
CSV_BOM = "﻿"  # so Excel reads the report's Thai as UTF-8


class ReportRow(BaseModel):
    """One glossary term found in one pair: a row of the downloadable report."""

    pair_id: str
    direction: str
    source_term: str
    approved_term: str
    status: str  # found / missing / wrong term
    wrong_variant: str = ""


REPORT_COLUMNS = list(ReportRow.model_fields)
_ROWS = TypeAdapter(list[ReportRow])


def report_rows(report: PairReport, pair_id: str) -> list[ReportRow]:
    return [
        ReportRow(
            pair_id=pair_id,
            direction=report.lang_pair,
            source_term=finding.source_term,
            approved_term=finding.target_term,
            status=STATUS_LABELS[finding_mark(finding)],
            wrong_variant=finding.forbidden_variant or "",
        )
        for finding in report.terms
    ]


@dataclass(frozen=True)
class PairView:
    """What the page shows for one checked pair."""

    request: TerminologyQaRequest
    report: PairReport
    marked: MarkedPair
    terms: list[tuple[TermFinding, Mark]]

    def count(self, mark: Mark) -> int:
        return sum(1 for _, m in self.terms if m == mark)

    @property
    def has_problem(self) -> bool:
        return any(m != "found" for _, m in self.terms)


def _view(request: TerminologyQaRequest, report: PairReport) -> PairView:
    marked = mark_pair(
        report,
        request.source_text,
        request.target_text,
        get_profile(request.source_lang),
        get_profile(request.target_lang),
    )
    return PairView(request, report, marked, [(f, finding_mark(f)) for f in report.terms])


@router.get("/ui/qa", response_class=HTMLResponse)
def qa_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "qa.html",
        {
            "page": "qa",
            "pairs": PAIRS,
            "default_domain": DEFAULT_DOMAIN,
            "max_pairs": MAX_QA_PAIRS,
        },
    )


class PairForm(BaseModel):
    """The single-pair form's fields."""

    source_text: str = ""
    target_text: str = ""
    pair: str = "en-th"
    # The form always sends a domain; FastAPI turns a blank field into this default, so
    # the default must be blank too: blank = no domain.
    domain: str = ""


@router.post("/ui/qa/check", response_class=HTMLResponse)
def check_pair_fragment(
    request: Request, glossary: GlossaryDep, form: Annotated[PairForm, Form()]
) -> HTMLResponse:
    """One pair's highlighted result (an htmx fragment), or a readable error."""
    if not form.source_text.strip() or not form.target_text.strip():
        return _error(request, 422, "Enter both the source text and the target text.")
    source_lang, target_lang = split_pair(form.pair)
    qa_request = TerminologyQaRequest(
        source_text=form.source_text,
        target_text=form.target_text,
        source_lang=source_lang,
        target_lang=target_lang,
        domain=_domain(form.domain),
    )
    try:
        [report] = qa_or_http_error(glossary, [qa_request], batch=False)
    except HTTPException as exc:
        return _error(request, exc.status_code, str(exc.detail))
    except Exception as exc:
        logger.error("UI terminology QA failed: %s", type(exc).__name__)
        return _error(request, 500, UNEXPECTED_ERROR)
    return templates.TemplateResponse(request, "_qa_pair.html", {"item": _view(qa_request, report)})


@router.post("/ui/qa/batch", response_class=HTMLResponse)
async def check_batch_fragment(
    request: Request,
    glossary: GlossaryDep,
    *,
    pairs_file: Annotated[UploadFile, Form()],
    pair: Annotated[str, Form()] = "en-th",
    domain: Annotated[str, Form()] = "",  # blank = no domain, as in PairForm
) -> HTMLResponse:
    """A batch file's summary, its problem pairs and the report download form."""
    name = pairs_file.filename or "pairs.csv"
    try:
        text = (await pairs_file.read()).decode("utf-8-sig")
    except UnicodeDecodeError:
        return _error(
            request,
            422,
            f"{name} is not UTF-8 text. In Excel, save it as “CSV UTF-8 (Comma delimited)”.",
        )
    source_lang, target_lang = split_pair(pair)
    try:
        qa_requests = read_pairs_text(
            name, text, source_lang=source_lang, target_lang=target_lang, domain=_domain(domain)
        )
    except PairFileError as exc:
        return _error(request, 422, str(exc))
    if len(qa_requests) > MAX_QA_PAIRS:
        return _error(
            request,
            422,
            f"{name} has {len(qa_requests)} pairs; check at most {MAX_QA_PAIRS} at a time.",
        )
    try:
        # The glossary is read from the database: keep it off the event loop.
        reports = await run_in_threadpool(qa_or_http_error, glossary, qa_requests, batch=True)
    except HTTPException as exc:
        return _error(request, exc.status_code, str(exc.detail))
    except Exception as exc:
        logger.error("UI terminology QA batch failed: %s", type(exc).__name__)
        return _error(request, 500, UNEXPECTED_ERROR)

    views = [_view(r, report) for r, report in zip(qa_requests, reports, strict=True)]
    # Found / missing / wrong as on the page and in the CSV (`finding_mark`): a term with a
    # banned variant is "wrong", not also "missing". Term accuracy stays the CLI's figure.
    counts = {mark: sum(view.count(mark) for view in views) for mark in STATUS_LABELS}
    report_fields = [
        _ROWS.dump_json(rows).decode("utf-8")
        for view in views
        if (rows := report_rows(view.report, view.request.id or ""))
    ]
    return templates.TemplateResponse(
        request,
        "_qa_batch.html",
        {
            "name": name,
            "summary": summarize(reports),
            "counts": counts,
            "problems": [view for view in views if view.has_problem],
            "report_fields": report_fields,
        },
    )


@router.post("/ui/qa/report")
def download_report(
    request: Request,
    rows: Annotated[list[str] | None, Form()] = None,
    name: Annotated[str, Form()] = "pairs",
) -> Response:
    """The batch report as a CSV file (UTF-8 with BOM, for Excel)."""
    try:
        report = [row for field in rows or [] for row in _ROWS.validate_json(field)]
    except ValidationError:
        return _error(request, 422, "The report could not be read. Check the file again.")
    out = io.StringIO(newline="")
    out.write(CSV_BOM)
    writer = csv.DictWriter(out, fieldnames=REPORT_COLUMNS, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(row.model_dump() for row in report)
    return Response(
        content=out.getvalue().encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{report_filename(name)}"'},
    )


def report_filename(name: str) -> str:
    """``claims batch.csv`` → ``claims-batch-terminology-qa.csv`` (safe in a header)."""
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", Path(name).stem).strip("-.") or "pairs"
    return f"{stem}-terminology-qa.csv"


def _domain(value: str) -> str | None:
    """The form's domain; blank = no domain (the report then says there is nothing to check)."""
    return " ".join(value.split()) or None


def _error(request: Request, status_code: int, message: str) -> HTMLResponse:
    return error(request, status_code, ERROR_TITLES.get(status_code, "Error"), message)
