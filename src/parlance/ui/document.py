"""Document page (PAR-150): upload a DOCX, PDF or page image, get a translated DOCX back.

Same code as `POST /translate/document`: `get_pipeline`, `get_document_options`,
`document_domain` and `document_or_http_error` (which runs `translate_file`, the one
entry point for a file), so the limits, file-type checks and error codes cannot differ.
The page only picks a readable title for each error. The finished translation is kept
in `DocumentStore` (ADR 0011) so the DOCX and its report can be downloaded by link.
"""

import logging
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, Response
from pydantic import ValidationError

from parlance.api.dependencies import (
    DocumentDomainDep,
    DocumentOptions,
    DocumentOptionsDep,
    PipelineDep,
    document_or_http_error,
)
from parlance.documents.service import DOCX_MEDIA_TYPE, SUPPORTED_SUFFIXES
from parlance.domains import DEFAULT_DOMAIN
from parlance.models import TranslationRequest
from parlance.pipeline.runner import TranslationPipeline
from parlance.profiles import get_profile
from parlance.sources.base import DocumentSourceError
from parlance.sources.document import NoTextLayerError
from parlance.sources.ocr import OcrUnavailableError
from parlance.ui.common import (
    FALLBACK_DOMAINS,
    PAIRS,
    UNEXPECTED_ERROR,
    Choice,
    error,
    split_pair,
    templates,
)
from parlance.ui.document_store import DocumentStoreDep, KeptDocument
from parlance.ui.translate import DEFAULT_MODE, MODES

logger = logging.getLogger(__name__)

router = APIRouter(include_in_schema=False)

PAGE_URL = "/ui/translate/document"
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
    notice: tuple[str, str] | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "translate_document.html",
        {
            "page": "translate",
            "switch": "document",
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
            "notice": notice,
        },
        status_code=status_code,
    )


@router.get(PAGE_URL, response_class=HTMLResponse)
def document_page(
    request: Request,
    pipeline: PipelineDep,
    options: DocumentOptionsDep,
    store: DocumentStoreDep,
) -> HTMLResponse:
    """The form at once; the domain picker loads after the page, as on the Text tab."""
    return _page(request, pipeline, options, store.retention)


@router.post(PAGE_URL, response_class=HTMLResponse)
def translate_document_fragment(
    request: Request,
    pipeline: PipelineDep,
    options: DocumentOptionsDep,
    store: DocumentStoreDep,
    *,
    domain: DocumentDomainDep,
    file: Annotated[UploadFile | None, File()] = None,
    pair: Annotated[str, Form()] = "en-th",
    register_id: Annotated[str, Form(alias="register")] = "",
    mode: Annotated[str, Form()] = DEFAULT_MODE,
    model: Annotated[str, Form()] = "",
) -> HTMLResponse:
    """The result panel for one document (an htmx fragment), or a readable error."""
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
    try:
        result = document_or_http_error(pipeline, options, data, file.filename, translation_request)
    except HTTPException as exc:
        return _error(request, exc.status_code, *error_text(exc))
    except Exception as exc:
        logger.error("UI document translation failed: %s", type(exc).__name__)
        return _error(request, 500, ERROR_TITLES[500], UNEXPECTED_ERROR)
    kept = store.keep(
        _display_name(file.filename),
        # The profiles' own codes, never the form values: the target names the download.
        source_code=get_profile(source_lang).code,
        target_code=get_profile(target_lang).code,
        domain=domain,
        translation=result,
    )
    return _result(request, kept, store.retention)


def _result(request: Request, kept: KeptDocument, retention: str) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "_document_result.html",
        {
            "kept": kept,
            "report": kept.translation.report,
            "source_name": get_profile(kept.source_code).name,
            "unread_label": pages_label(kept.translation.report.unread_pages),
            "retention": retention,
        },
    )


def pages_label(pages: list[int]) -> str:
    """``[4]`` → ``"Page 4"``, ``[2, 4, 9]`` → ``"Pages 2, 4 and 9"``."""
    if len(pages) <= 1:
        return f"Page {pages[0]}" if pages else ""
    *rest, last = (str(page) for page in pages)
    return f"Pages {', '.join(rest)} and {last}"


@router.get(PAGE_URL + "/{document_id}/docx", response_model=None)
def download_docx(
    request: Request,
    document_id: str,
    pipeline: PipelineDep,
    options: DocumentOptionsDep,
    store: DocumentStoreDep,
) -> Response:
    """The translated DOCX, named as the API names it (``translated.<code>.docx``)."""
    kept = store.get(document_id)
    if kept is None:
        return _gone_page(request, pipeline, options, store.retention)
    return Response(
        content=kept.translation.docx,
        media_type=DOCX_MEDIA_TYPE,
        headers={"Content-Disposition": f'attachment; filename="{kept.download_name}"'},
    )


@router.get(PAGE_URL + "/{document_id}/report", response_model=None)
def download_report(
    request: Request,
    document_id: str,
    pipeline: PipelineDep,
    options: DocumentOptionsDep,
    store: DocumentStoreDep,
) -> Response:
    """The whole report as JSON (no document text; every failed block listed)."""
    kept = store.get(document_id)
    if kept is None:
        return _gone_page(request, pipeline, options, store.retention)
    return Response(
        content=kept.translation.report.model_dump_json(indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{kept.report_name}"'},
    )


def gone_message(retention: str) -> str:
    return (
        f"Results are kept for {retention} and do not survive a server restart. "
        "Upload the document again."
    )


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
