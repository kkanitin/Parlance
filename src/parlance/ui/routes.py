"""UI pages, mounted on the API app; see ADR 0009.

Each page module (`translate`, `document`, `media`, `review`, `qa`, `results`) calls the same
dependencies and functions as its JSON endpoint (`api/dependencies.py`). Pages parse form
input and render templates; they hold no translation, review or QA logic of their own.
Never log customer text from a UI route (same rule as tracing).
"""

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from parlance.ui import document, media, qa, results, review, translate
from parlance.ui.common import STATIC_URL, static_files, templates

__all__ = ["STATIC_URL", "router", "static_files"]

router = APIRouter(include_in_schema=False)


@router.get("/")
def root() -> RedirectResponse:
    """The API root opens the UI."""
    return RedirectResponse(url="/ui")


@router.get("/ui", response_class=HTMLResponse)
def home(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "home.html", {"page": "home"})


router.include_router(translate.router)
router.include_router(document.router)
router.include_router(media.router)
router.include_router(review.router)
router.include_router(qa.router)
router.include_router(results.router)
