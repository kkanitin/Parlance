"""UI pages. Mounted on the API app; see ADR 0009.

Pages and htmx fragments call the same dependencies and functions as the JSON
endpoints (`get_pipeline`, `translate_or_http_error`, ...). They parse form input
and render templates; they hold no translation, review or QA logic of their own.
Never log customer text here (same rule as tracing).
"""

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, ValidationError

from parlance import __version__
from parlance.api.dependencies import PipelineDep, translate_or_http_error
from parlance.models import Mode, TranslationRequest, TranslationResult

logger = logging.getLogger(__name__)

UI_DIR = Path(__file__).resolve().parent
STATIC_URL = "/ui/static"

templates = Jinja2Templates(directory=UI_DIR / "templates")
templates.env.globals["version"] = __version__
static_files = StaticFiles(directory=UI_DIR / "static")

router = APIRouter(include_in_schema=False)


@dataclass(frozen=True)
class Choice:
    value: str
    label: str


# Translation directions offered by the form, as `<source>-<target>`.
PAIRS = [Choice("th-en", "Thai → English"), Choice("en-th", "English → Thai")]
MODES = [
    Choice(Mode.PLAIN.value, "plain (no context)"),
    Choice(Mode.GLOSSARY.value, "glossary"),
    Choice(Mode.FULL.value, "full (all context)"),
    Choice(Mode.GOOGLE.value, "Google Translate (baseline)"),
]
DEFAULT_MODE = Mode.FULL.value
DEFAULT_DOMAIN = "insurance"


@router.get("/")
def root() -> RedirectResponse:
    """The API root opens the UI."""
    return RedirectResponse(url="/ui")


@router.get("/ui", response_class=HTMLResponse)
def home(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "home.html", {"page": "home"})


@router.get("/ui/translate", response_class=HTMLResponse)
def translate_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "translate.html",
        {
            "page": "translate",
            "pairs": PAIRS,
            "modes": MODES,
            "default_mode": DEFAULT_MODE,
            "default_domain": DEFAULT_DOMAIN,
        },
    )


class TranslateForm(BaseModel):
    """The translate page's form fields."""

    text: str = ""
    pair: str = "th-en"
    domain: str = DEFAULT_DOMAIN
    mode: str = DEFAULT_MODE


@router.post("/ui/translate", response_class=HTMLResponse)
def translate_fragment(
    request: Request, pipeline: PipelineDep, form: Annotated[TranslateForm, Form()]
) -> HTMLResponse:
    """The result panel for one translation (an htmx fragment), or a readable error."""
    source_lang, _, target_lang = form.pair.partition("-")
    try:
        translation_request = TranslationRequest(
            text=form.text,
            source_lang=source_lang,
            target_lang=target_lang,
            domain=form.domain.strip() or DEFAULT_DOMAIN,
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
        return _error(request, 500, "Something went wrong. See the server log.")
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


ERROR_TITLES = {
    422: "The request could not be translated",
    502: "The translation back-end failed",
    503: "This mode is not available",
}


def _error(request: Request, status_code: int, message: str) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "_error.html",
        {"title": ERROR_TITLES.get(status_code, "Error"), "message": message},
        status_code=status_code,
    )
