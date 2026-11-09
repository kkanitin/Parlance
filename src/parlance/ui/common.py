"""Shared pieces of the UI pages: templates, static files, form choices, errors."""

from dataclasses import dataclass
from pathlib import Path

from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from parlance import __version__

UI_DIR = Path(__file__).resolve().parent
STATIC_URL = "/ui/static"

templates = Jinja2Templates(directory=UI_DIR / "templates")
templates.env.globals["version"] = __version__
static_files = StaticFiles(directory=UI_DIR / "static")


@dataclass(frozen=True)
class Choice:
    value: str
    label: str


# Translation directions offered by the forms, as `<source>-<target>`.
PAIRS = [Choice("th-en", "Thai → English"), Choice("en-th", "English → Thai")]
DEFAULT_DOMAIN = "insurance"
UNEXPECTED_ERROR = "Something went wrong. See the server log."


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
