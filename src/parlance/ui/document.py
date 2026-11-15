"""Document page (PAR-150, PAR-151): upload a DOCX, PDF or page image, get a DOCX back.

Same code as `POST /translate/document`: `get_pipeline`, `get_document_options`,
`document_domain` and `document_or_http_error` (which runs `translate_file`, the one
entry point for a file), so the limits, file-type checks and error codes cannot differ.
The page only picks a readable title for each error.

A document can take longer than a request should wait, so the page runs it as a
`DocumentJob` on its own thread (ADR 0011): the upload returns a progress panel at once,
which polls `GET .../jobs/{id}` until the job ends, can cancel it between blocks, and
then shows the result with links to the DOCX and report the job keeps for an hour.
"""

from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, Response
from pydantic import ValidationError

from parlance.api.dependencies import (
    DocumentDomainDep,
    DocumentOptions,
    DocumentOptionsDep,
    PipelineDep,
    document_or_http_error,
)
from parlance.documents.service import DOCX_MEDIA_TYPE, SUPPORTED_SUFFIXES, DocumentTranslation
from parlance.domains import DEFAULT_DOMAIN
from parlance.errors import RequestError
from parlance.models import TranslationRequest
from parlance.pipeline.runner import TranslationPipeline
from parlance.profiles import get_profile
from parlance.sources.base import DocumentSourceError
from parlance.sources.document import NoTextLayerError
from parlance.sources.ocr import OcrUnavailableError
from parlance.ui.common import (
    FALLBACK_DOMAINS,
    PAIRS,
    Choice,
    error,
    split_pair,
    templates,
)
from parlance.ui.document_store import (
    DocumentJob,
    DocumentJobsDep,
    DocumentJobStore,
    JobFailedError,
    JobFailure,
    JobView,
    TooManyJobsError,
)
from parlance.ui.translate import DEFAULT_MODE, MODES

router = APIRouter(include_in_schema=False)

PAGE_URL = "/ui/translate/document"
JOBS_URL = PAGE_URL + "/jobs"
ACCEPT = ",".join(SUPPORTED_SUFFIXES)

ERROR_TITLES = {
    413: "The document is over a limit",
    415: "This file type is not supported",
    422: "The document could not be translated",
    500: "The translation failed",
    502: "The translation back-end failed",
    503: "A service is not available",
}
GONE_TITLE = "This translation is no longer here"
# What to do next, after the shared error's own detail.
ADVICE = {
    413: "Split it and translate the parts one at a time.",
    415: "For plain text, use the Text tab.",
}
NO_TEXT_LAYER = (
    "This PDF has no text layer",
    "It looks scanned. Upload the DOCX or a text PDF, or ask whoever runs Parlance to "
    "install the ocr extra.",
)
IMAGE_NEEDS_OCR = (
    "Images need OCR",
    "Reading a PNG or JPEG needs the ocr extra, which is not installed here.",
)
UNREADABLE = (
    "This file could not be opened",
    "It may be damaged or password-protected. Save a new copy and upload that.",
)


def _sentence(detail: str) -> str:
    """``"the file is 9 MB; the limit is 5 MB"`` → ``"The file is 9 MB; the limit is 5 MB."``"""
    text = detail.strip().rstrip(".")
    return f"{text[:1].upper()}{text[1:]}." if text else ""


def error_text(exc: HTTPException) -> tuple[str, str]:
    """A title and message for the error panel; the cause only picks the wording.

    Every message is the shared error's own detail or fixed text, never customer text.
    """
    cause = exc.__cause__
    detail = str(exc.detail)
    title, message = ERROR_TITLES.get(exc.status_code, "Error"), detail
    if isinstance(cause, NoTextLayerError):
        title, message = NO_TEXT_LAYER
    elif isinstance(cause, OcrUnavailableError):
        if detail.startswith("an image needs OCR"):
            title, message = IMAGE_NEEDS_OCR
        else:
            title, message = "OCR is not available", _sentence(detail)
    elif exc.status_code in ADVICE:
        message = f"{_sentence(detail)} {ADVICE[exc.status_code]}"
    elif exc.status_code == 422 and isinstance(cause, DocumentSourceError):
        title, message = UNREADABLE
    return title, message


def _register_groups() -> list[tuple[str, list[Choice]]]:
    """Each target language's registers, as `<optgroup>`s (one per target in PAIRS)."""
    groups: list[tuple[str, list[Choice]]] = []
    seen: set[str] = set()
    for pair in PAIRS:
        profile = get_profile(split_pair(pair.value)[1])
        if profile.code in seen:
            continue
        seen.add(profile.code)
        choices = [
            Choice(option.id, option.id.replace("_", " ")) for option in profile.register_options()
        ]
        groups.append((f"Into {profile.name}", choices))
    return groups


def _model_choices(pipeline: TranslationPipeline) -> list[Choice]:
    """Blank = the default model (the API's default); then every other configured model."""
    models = pipeline.models
    default = f"Default model ({models[0]})" if models else "Default model"
    return [Choice("", default), *(Choice(m, m) for m in models[1:])]


def _megabytes(max_bytes: int) -> str:
    return f"{max_bytes / 1024 / 1024:g}"


def _page(
    request: Request,
    pipeline: TranslationPipeline,
    options: DocumentOptions,
    retention: str,
    *,
    job_id: str | None = None,
    notice: tuple[str, str] | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "translate_document.html",
        {
            "page": "translate",
            "pairs": PAIRS,
            "default_pair": "en-th",
            "modes": MODES,
            "default_mode": DEFAULT_MODE,
            "domains": FALLBACK_DOMAINS,
            "selected_domain": DEFAULT_DOMAIN,
            "loading": True,
            "available": True,
            "register_groups": _register_groups(),
            "models": _model_choices(pipeline),
            "accept": ACCEPT,
            "max_mb": _megabytes(options.limits.max_bytes),
            "max_pages": options.limits.max_pages,
            "max_blocks": options.limits.max_blocks,
            "ocr_installed": options.ocr.engine is not None,
            "retention": retention,
            "job_id": job_id,
            "notice": notice,
        },
        status_code=status_code,
    )


@router.get(PAGE_URL, response_class=HTMLResponse)
def document_page(
    request: Request,
    pipeline: PipelineDep,
    options: DocumentOptionsDep,
    jobs: DocumentJobsDep,
    job: Annotated[str | None, Query()] = None,
) -> HTMLResponse:
    """The form at once; the domain picker loads after the page, as on the Text tab.

    With ``?job=<id>`` (pushed into the address bar when a document starts), the result
    area loads that job's state after the page, so a reload finds a running or finished
    translation again.
    """
    return _page(request, pipeline, options, jobs.retention, job_id=job)


@router.post(PAGE_URL, response_class=HTMLResponse)
def start_document(
    request: Request,
    pipeline: PipelineDep,
    options: DocumentOptionsDep,
    jobs: DocumentJobsDep,
    *,
    domain: DocumentDomainDep,
    file: Annotated[UploadFile | None, File()] = None,
    pair: Annotated[str, Form()] = "en-th",
    register_id: Annotated[str, Form(alias="register")] = "",
    mode: Annotated[str, Form()] = DEFAULT_MODE,
    model: Annotated[str, Form()] = "",
) -> HTMLResponse:
    """Start translating one document in the background (PAR-151) and show its progress.

    The response comes back at once, so a long document never meets the request
    timeout; the progress panel polls `GET .../jobs/{id}` until the job ends.
    """
    if file is None or not file.filename:
        return _error(request, 422, ERROR_TITLES[422], "Choose a file to translate.")
    source_lang, target_lang = split_pair(pair)
    try:
        translation_request = TranslationRequest(
            text="",
            source_lang=source_lang,
            target_lang=target_lang,
            domain=domain,
            register_id=register_id or None,
            mode=mode,  # validated by pydantic
            model=model or None,
        )
    except ValidationError as exc:
        # Only fixed text: the pair is not customer text, but nothing from the form is echoed.
        bad_mode = any(e["loc"][:1] == ("mode",) for e in exc.errors())
        message = "Unknown mode." if bad_mode else "Choose a direction from the list."
        return _error(request, 422, ERROR_TITLES[422], message)
    data = file.file.read(options.limits.max_bytes + 1)  # one byte over: "too large"
    filename = file.filename

    def work(job: DocumentJob) -> DocumentTranslation:
        try:
            return document_or_http_error(
                pipeline, options, data, filename, translation_request, progress=job
            )
        except HTTPException as exc:
            raise JobFailedError(JobFailure(exc.status_code, *error_text(exc))) from exc

    try:
        source_code = get_profile(source_lang).code
        target_code = get_profile(target_lang).code
    except RequestError as exc:  # unknown language: no job, the same 422 as the API
        return _error(request, 422, ERROR_TITLES[422], str(exc))
    job = DocumentJob(
        _display_name(filename),
        # The profiles' own codes, never the form values: the target names the download.
        source_code=source_code,
        target_code=target_code,
        domain=domain,
    )
    try:
        jobs.start(job, work)
    except TooManyJobsError:
        return _error(
            request,
            429,
            "Documents are already translating",
            f"{jobs.max_running} documents are translating now. Wait for one to finish, "
            "then try again.",
        )
    response = _job_state(request, job.view(), jobs.retention)
    response.headers["HX-Push-Url"] = f"{PAGE_URL}?job={job.id}"
    return response


@router.get(JOBS_URL + "/{job_id}", response_class=HTMLResponse)
def job_state(request: Request, job_id: str, jobs: DocumentJobsDep) -> HTMLResponse:
    """Where a job is (the progress panel polls this): progress, result, or why it ended."""
    job = jobs.get(job_id)
    if job is None:
        return _gone(request, jobs.retention)
    return _job_state(request, job.view(), jobs.retention)


@router.post(JOBS_URL + "/{job_id}/cancel", response_class=HTMLResponse)
def cancel_job(request: Request, job_id: str, jobs: DocumentJobsDep) -> HTMLResponse:
    """Stop the job before its next model call; the panel says so until it has stopped."""
    job = jobs.get(job_id)
    if job is None:
        return _gone(request, jobs.retention)
    job.cancel()
    return _job_state(request, job.view(), jobs.retention)


def _job_state(request: Request, job: JobView, retention: str) -> HTMLResponse:
    if job.failure is not None:
        failure = job.failure
        return _error(request, failure.status_code, failure.title, failure.message)
    if job.result is not None:
        report = job.result.report
        return templates.TemplateResponse(
            request,
            "_document_result.html",
            {
                "job": job,
                "report": report,
                "source_name": get_profile(job.source_code).name,
                "unread_label": pages_label(report.unread_pages),
                "retention": retention,
            },
        )
    template = "_document_cancelled.html" if job.status == "cancelled" else "_document_job.html"
    return templates.TemplateResponse(
        request, template, {"job": job, "retention": retention, "jobs_url": JOBS_URL}
    )


def pages_label(pages: list[int]) -> str:
    """``[4]`` → ``"Page 4"``, ``[2, 4, 9]`` → ``"Pages 2, 4 and 9"``."""
    if len(pages) <= 1:
        return f"Page {pages[0]}" if pages else ""
    *rest, last = (str(page) for page in pages)
    return f"Pages {', '.join(rest)} and {last}"


@router.get(JOBS_URL + "/{job_id}/docx", response_model=None)
def download_docx(
    request: Request,
    job_id: str,
    pipeline: PipelineDep,
    options: DocumentOptionsDep,
    jobs: DocumentJobsDep,
) -> Response:
    """The translated DOCX, named as the API names it (``translated.<code>.docx``)."""
    job = _finished(jobs, job_id)
    if job is None or job.result is None:
        return _gone_page(request, pipeline, options, jobs.retention)
    return Response(
        content=job.result.docx,
        media_type=DOCX_MEDIA_TYPE,
        headers={"Content-Disposition": f'attachment; filename="{job.download_name}"'},
    )


@router.get(JOBS_URL + "/{job_id}/report", response_model=None)
def download_report(
    request: Request,
    job_id: str,
    pipeline: PipelineDep,
    options: DocumentOptionsDep,
    jobs: DocumentJobsDep,
) -> Response:
    """The whole report as JSON (no document text; every failed block listed)."""
    job = _finished(jobs, job_id)
    if job is None or job.result is None:
        return _gone_page(request, pipeline, options, jobs.retention)
    return Response(
        content=job.result.report.model_dump_json(indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{job.report_name}"'},
    )


def _finished(jobs: DocumentJobStore, job_id: str) -> JobView | None:
    job = jobs.get(job_id)
    return job.view() if job is not None else None


def gone_message(retention: str) -> str:
    return (
        f"Results are kept for {retention} and do not survive a server restart. "
        "Upload the document again."
    )


def _gone(request: Request, retention: str) -> HTMLResponse:
    """A job that expired or was lost in a restart: a 404 panel (which ends the polling)."""
    return _error(request, 404, GONE_TITLE, gone_message(retention))


def _gone_page(
    request: Request, pipeline: TranslationPipeline, options: DocumentOptions, retention: str
) -> HTMLResponse:
    """A download link followed after the result expired: the page, saying so."""
    notice = (GONE_TITLE, gone_message(retention))
    return _page(request, pipeline, options, retention, notice=notice, status_code=404)


def _display_name(filename: str) -> str:
    """The file's own name, without any folder a browser sent along."""
    return filename.replace("\\", "/").rsplit("/", maxsplit=1)[-1]


def _error(request: Request, status_code: int, title: str, message: str) -> HTMLResponse:
    return error(request, status_code, title, message)
