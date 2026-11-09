"""Eval results pages (PAR-102): same run store and 404 mapping as `GET /runs`.

Read-only: every route is a GET over finished runs, and nothing here builds a
pipeline or calls a model, so browsing results never starts a paid eval run.
The tables are the cells `report.py` writes into summary.md.
"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse

from parlance.api.dependencies import RunStoreDep, run_or_http_error
from parlance.ui.common import templates

router = APIRouter(include_in_schema=False)

ITEMS_PER_PAGE = 50


@router.get("/ui/results", response_class=HTMLResponse)
def results_page(request: Request, store: RunStoreDep) -> HTMLResponse:
    return templates.TemplateResponse(
        request, "results.html", {"page": "results", "runs": store.list_runs()}
    )


# Item routes first: `{run_id:path}` would otherwise swallow `/items`.
@router.get("/ui/results/{run_id:path}/items/{item_id}", response_class=HTMLResponse)
def item_page(request: Request, store: RunStoreDep, run_id: str, item_id: str) -> HTMLResponse:
    try:
        item = run_or_http_error(lambda: store.get_item(run_id, item_id))
        info = run_or_http_error(lambda: store.get_run(run_id)).info
    except HTTPException as exc:
        return _not_found(request, exc)
    source_lang, _, target_lang = item.pair.partition("->")
    return templates.TemplateResponse(
        request,
        "results_item.html",
        {
            "page": "results",
            "info": info,
            "item": item,
            "source_lang": source_lang,
            "target_lang": target_lang,
        },
    )


@router.get("/ui/results/{run_id:path}/items", response_class=HTMLResponse)
def items_page(
    request: Request,
    store: RunStoreDep,
    run_id: str,
    pair: str | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> HTMLResponse:
    try:
        info = run_or_http_error(lambda: store.get_run(run_id)).info
        items = run_or_http_error(
            lambda: store.list_items(run_id, pair or None, offset, ITEMS_PER_PAGE)
        )
    except HTTPException as exc:
        return _not_found(request, exc)
    return templates.TemplateResponse(
        request,
        "results_items.html",
        {"page": "results", "info": info, "items": items, "pair": pair or ""},
    )


@router.get("/ui/results/{run_id:path}", response_class=HTMLResponse)
def run_page(request: Request, store: RunStoreDep, run_id: str) -> HTMLResponse:
    try:
        run = run_or_http_error(lambda: store.get_run(run_id))
    except HTTPException as exc:
        return _not_found(request, exc)
    return templates.TemplateResponse(
        request, "results_run.html", {"page": "results", "run": run, "info": run.info}
    )


def _not_found(request: Request, exc: HTTPException) -> HTMLResponse:
    # The detail names the run or item id from the URL only, never results text.
    return templates.TemplateResponse(
        request,
        "results_missing.html",
        {"page": "results", "title": "Not found", "message": str(exc.detail)},
        status_code=exc.status_code,
    )
