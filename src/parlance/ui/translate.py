"""Translate page (PAR-99): same pipeline and error mapping as `POST /translate`."""

import logging
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ValidationError

from parlance.api.dependencies import PipelineDep, translate_or_http_error
from parlance.domains import DEFAULT_DOMAIN
from parlance.models import Mode, TranslationRequest, TranslationResult
from parlance.ui.common import (
    PAIRS,
    UNEXPECTED_ERROR,
    Choice,
    domain_choices,
    error,
    split_pair,
    templates,
)

logger = logging.getLogger(__name__)

router = APIRouter(include_in_schema=False)

MODES = [
    Choice(Mode.PLAIN.value, "plain (no context)"),
    Choice(Mode.GLOSSARY.value, "glossary"),
    Choice(Mode.FULL.value, "full (all context)"),
    Choice(Mode.GOOGLE.value, "Google Translate (baseline)"),
]
DEFAULT_MODE = Mode.FULL.value

ERROR_TITLES = {
    422: "The request could not be translated",
    502: "The translation back-end failed",
    503: "This mode is not available",
}


@router.get("/ui/translate", response_class=HTMLResponse)
def translate_page(request: Request, pipeline: PipelineDep) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "translate.html",
        {
            "page": "translate",
            "pairs": PAIRS,
            "modes": MODES,
            "default_mode": DEFAULT_MODE,
            "domains": domain_choices(pipeline.domains),
            "default_domain": DEFAULT_DOMAIN,
        },
    )


class TranslateForm(BaseModel):
    """The translate page's form fields."""

    text: str = ""
    pair: str = "th-en"
    # The form always sends a domain; FastAPI turns a blank field into this default, so
    # the default must be blank too: blank = no domain.
    domain: str = ""
    mode: str = DEFAULT_MODE


@router.post("/ui/translate", response_class=HTMLResponse)
def translate_fragment(
    request: Request, pipeline: PipelineDep, form: Annotated[TranslateForm, Form()]
) -> HTMLResponse:
    """The result panel for one translation (an htmx fragment), or a readable error."""
    source_lang, target_lang = split_pair(form.pair)
    try:
        translation_request = TranslationRequest(
            text=form.text,
            source_lang=source_lang,
            target_lang=target_lang,
            domain=form.domain,  # blank = no domain
            mode=form.mode,  # validated by pydantic
        )
    except ValidationError:
        return _error(request, 422, f"Unknown mode {form.mode!r}.")
    try:
        result = translate_or_http_error(pipeline, translation_request)
    except HTTPException as exc:
        return _error(request, exc.status_code, str(exc.detail))
    except Exception as exc:
        # Unexpected: log the type only, since the message may echo the request text.
        logger.error("UI translate failed: %s", type(exc).__name__)
        return _error(request, 500, UNEXPECTED_ERROR)
    return templates.TemplateResponse(
        request,
        "_translation_result.html",
        {"result": result, "target_lang": target_lang, "source_lang": source_lang}
        | _term_rows(result),
    )


def _term_rows(result: TranslationResult) -> dict[str, object]:
    """Each matched glossary term with its post-check status."""
    status = {term_id: "hit" for term_id in result.terms.hit}
    status |= {term_id: "missed" for term_id in result.terms.missed}
    status |= {term_id: "forbidden" for term_id in result.terms.forbidden_used}
    rows = [(term, status.get(term.term_id, "")) for term in result.matched_terms]
    return {"term_rows": rows}


def _error(request: Request, status_code: int, message: str) -> HTMLResponse:
    return error(request, status_code, ERROR_TITLES.get(status_code, "Error"), message)
