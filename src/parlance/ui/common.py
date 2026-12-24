"""Shared pieces of the UI pages: templates, static files, form choices, errors."""

import logging
import mimetypes
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from parlance import __version__
from parlance.api.dependencies import INTERNAL_ERROR_DETAIL
from parlance.config import get_settings
from parlance.domains import DEFAULT_DOMAIN
from parlance.pipeline.runner import TranslationPipeline
from parlance.profiles import get_profile

logger = logging.getLogger(__name__)

UI_DIR = Path(__file__).resolve().parent
STATIC_URL = "/ui/static"

# How long the browser waits for any UI request before showing a timeout panel (PAR-149).
# Generous on purpose: one translation is a model call per segment, so long text takes
# minutes; the server's own LLM and database timeouts end a stuck request well before.
UI_REQUEST_TIMEOUT_SECONDS = 600

templates = Jinja2Templates(directory=UI_DIR / "templates")
templates.env.globals["version"] = __version__
templates.env.globals["request_timeout_ms"] = UI_REQUEST_TIMEOUT_SECONDS * 1000
# Which translation methods the tabs and home cards offer (PAR-246); called per render.
templates.env.globals["documents_on"] = lambda: get_settings().document_translation_enabled
templates.env.globals["media_on"] = lambda: get_settings().media_translation_enabled
# Python 3.12 has no type for .woff2, so the vendored fonts would go out as text/plain.
mimetypes.add_type("font/woff2", ".woff2")
static_files = StaticFiles(directory=UI_DIR / "static")


@dataclass(frozen=True)
class Choice:
    value: str
    label: str


# Translation directions offered by the forms, as `<source>-<target>`.
PAIRS = [Choice("th-en", "Thai → English"), Choice("en-th", "English → Thai")]
UNEXPECTED_ERROR = INTERNAL_ERROR_DETAIL  # the JSON API's 500 detail, so both say the same
NO_DOMAIN = Choice("", "No domain (general text)")


# Offered before the domains are read, and when they cannot be (database down).
FALLBACK_DOMAINS = [NO_DOMAIN, Choice(DEFAULT_DOMAIN, DEFAULT_DOMAIN)]


def load_domains(list_domains: Callable[[], list[str]]) -> tuple[list[Choice], bool]:
    """The domain picker and whether the domains could be read.

    No domain comes first, then every domain with data, the default included. Domains
    come from the glossary and translation memory, so importing data for a new domain
    adds it here. If they cannot be read (database down), the result is
    ``(FALLBACK_DOMAINS, False)``; translating with a domain then fails with the usual error.
    """
    try:
        found = set(list_domains())
    except Exception as exc:
        logger.warning("Could not list domains: %s", type(exc).__name__)
        return FALLBACK_DOMAINS, False
    return [NO_DOMAIN, *(Choice(d, d) for d in sorted(found | {DEFAULT_DOMAIN}))], True


def register_groups(target_codes: Iterable[str]) -> list[tuple[str, list[Choice]]]:
    """Each target language's registers, as `<optgroup>`s ("Into Thai": formal, ...)."""
    groups: list[tuple[str, list[Choice]]] = []
    seen: set[str] = set()
    for code in target_codes:
        profile = get_profile(code)
        if profile.code in seen:
            continue
        seen.add(profile.code)
        choices = [
            Choice(option.id, option.id.replace("_", " ")) for option in profile.register_options()
        ]
        groups.append((f"Into {profile.name}", choices))
    return groups


def model_choices(pipeline: TranslationPipeline) -> list[Choice]:
    """Blank = the default model (the API's default); then every other configured model."""
    models = pipeline.models
    default = f"Default model ({models[0]})" if models else "Default model"
    return [Choice("", default), *(Choice(m, m) for m in models[1:])]


def split_pair(pair: str) -> tuple[str, str]:
    """``"th-en"`` → ``("th", "en")``; languages are validated by the profiles later."""
    source_lang, _, target_lang = pair.partition("-")
    return source_lang, target_lang


def error(request: Request, status_code: int, title: str, message: str) -> HTMLResponse:
    """A readable error panel with the real status code (base.html lets htmx swap it in).

    ``message`` must never contain customer text.
    """
    return templates.TemplateResponse(
        request,
        "_error.html",
        {"title": title, "message": message},
        status_code=status_code,
    )


def method_off(request: Request, method: str, setting: str) -> HTMLResponse:
    """The 404 for a translation method that is turned off (PAR-246).

    An htmx request gets the error panel; a visit (an old bookmark) gets a whole page.
    """
    title = f"{method} is turned off"
    message = f"To use it, ask whoever runs Parlance to set {setting}=true and restart."
    if request.headers.get("HX-Request"):
        return error(request, 404, title, message)
    return templates.TemplateResponse(
        request,
        "method_off.html",
        {"page": "translate", "title": title, "message": message},
        status_code=404,
    )
