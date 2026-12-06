"""Translate page (PAR-99): same pipeline and error mapping as `POST /translate`."""

import logging
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ValidationError

from parlance.api.dependencies import PipelineDep, translate_or_http_error
from parlance.domains import DEFAULT_DOMAIN
from parlance.models import Mode, TranslationRequest, TranslationResult
from parlance.ui.common import (
    FALLBACK_DOMAINS,
    PAIRS,
    UNEXPECTED_ERROR,
    Choice,
    error,
    load_domains,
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
    Choice(Mode.DEEPL.value, "DeepL (baseline)"),
]
DEFAULT_MODE = Mode.FULL.value

ERROR_TITLES = {
    422: "The request could not be translated",
    502: "The translation back-end failed",
    503: "A service is not available",  # Google/DeepL not configured, or the database is down
}


@router.get("/ui/translate", response_class=HTMLResponse)
def translate_page(request: Request) -> HTMLResponse:
    """The form, at once: the domain picker starts with the fallback choices and loads the
    real list afterwards (``/ui/translate/domains``), so a slow or down database never
    holds up the page (PAR-149)."""
    return templates.TemplateResponse(
        request,
        "translate.html",
        {
            "page": "translate",
            "pairs": PAIRS,
            "modes": MODES,
            "default_mode": DEFAULT_MODE,
            "domains": FALLBACK_DOMAINS,
            "selected_domain": DEFAULT_DOMAIN,
            "loading": True,
            "available": True,
        },
    )


@router.get("/ui/translate/domains", response_class=HTMLResponse)
def domain_picker(
    request: Request,
    pipeline: PipelineDep,
    domain: Annotated[str | None, Query()] = None,
) -> HTMLResponse:
    """The domain picker fragment with every domain that has data.

    ``domain`` is the choice shown while it loaded, kept if still offered. If the domains
    cannot be read, the fallback choices come back with a warning (still a 200: the form
    keeps working, and translating says what is wrong).
    """
    domains, available = load_domains(pipeline.domains)
    offered = {choice.value for choice in domains}
    selected = domain if domain is not None and domain in offered else DEFAULT_DOMAIN
    return templates.TemplateResponse(
        request,
        "_domain_select.html",
        {"domains": domains, "selected_domain": selected, "loading": False, "available": available},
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
    status = dict.fromkeys(result.terms.hit, "hit")
    status |= dict.fromkeys(result.terms.missed, "missed")
    status |= dict.fromkeys(result.terms.forbidden_used, "forbidden")
    rows = [(term, status.get(term.term_id, "")) for term in result.matched_terms]
    return {"term_rows": rows}


def _error(request: Request, status_code: int, message: str) -> HTMLResponse:
    return error(request, status_code, ERROR_TITLES.get(status_code, "Error"), message)
