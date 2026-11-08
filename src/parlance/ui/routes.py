"""UI pages. Mounted on the API app; see ADR 0009.

Pages and htmx fragments call the same dependencies and functions as the JSON
endpoints (`get_pipeline`, `write_reviews`, ...). They parse form input and render
templates; they hold no translation, review or QA logic of their own.
"""

from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from parlance import __version__

UI_DIR = Path(__file__).resolve().parent
STATIC_URL = "/ui/static"

templates = Jinja2Templates(directory=UI_DIR / "templates")
static_files = StaticFiles(directory=UI_DIR / "static")

router = APIRouter(include_in_schema=False)


@router.get("/")
def root() -> RedirectResponse:
    """The API root opens the UI."""
    return RedirectResponse(url="/ui")


@router.get("/ui", response_class=HTMLResponse)
def home(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "home.html", {"version": __version__})
