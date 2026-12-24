"""Oversized uploads are refused before the body is read (PAR-143)."""

import asyncio
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import get_type_hints

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from starlette.responses import PlainTextResponse, Response
from starlette.types import Message, Receive, Scope, Send

from parlance.api.app import UPLOAD_PATHS, app, get_document_options, get_pipeline
from parlance.api.dependencies import DocumentOptions
from parlance.api.upload_limit import ENVELOPE_BYTES, UploadLimitMiddleware
from parlance.documents.service import DocumentLimits
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.pipeline.runner import TranslationPipeline
from parlance.prompt_template import PromptBuilder
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from tests.fakes import FakeChatModel

# Both methods are off by default (PAR-246).
pytestmark = pytest.mark.usefixtures("translation_methods_on")

ROOT = Path(__file__).resolve().parents[2]
DOCX = (ROOT / "tests" / "fixtures" / "documents" / "policy_en.docx").read_bytes()
LIMIT = 1000


# --- the middleware alone, at the ASGI level ------------------------------------------


async def _app_must_not_run(scope: Scope, receive: Receive, send: Send) -> None:
    raise AssertionError("the route ran")


async def _receive_must_not_be_called() -> Message:
    raise AssertionError("the body was read")


def _refuse(scope: Scope, status_code: int, message: str) -> Response:
    return PlainTextResponse(message, status_code=status_code)


def _call(headers: list[tuple[bytes, bytes]], path: str = "/upload") -> list[Message]:
    middleware = UploadLimitMiddleware(
        _app_must_not_run, paths={"/upload"}, max_bytes=lambda _path: LIMIT, refuse=_refuse
    )
    sent: list[Message] = []

    async def send(message: Message) -> None:
        sent.append(message)

    scope: Scope = {"type": "http", "method": "POST", "path": path, "headers": headers}
    asyncio.run(middleware(scope, _receive_must_not_be_called, send))
    return sent


def test_an_over_limit_content_length_is_413_without_reading_the_body() -> None:
    too_big = str(LIMIT + ENVELOPE_BYTES + 1).encode()
    sent = _call([(b"content-length", too_big)])
    assert sent[0]["status"] == 413
    assert b"the limit is 0 MB" in sent[1]["body"]


def test_a_chunked_upload_without_a_length_is_refused() -> None:
    sent = _call([(b"transfer-encoding", b"chunked")])
    assert sent[0]["status"] == 411
    assert b"Content-Length" in sent[1]["body"]


def test_other_paths_and_methods_pass_through() -> None:
    reached: list[str] = []

    async def inner(scope: Scope, receive: Receive, send: Send) -> None:
        reached.append(f"{scope['method']} {scope['path']}")

    middleware = UploadLimitMiddleware(
        inner, paths={"/upload"}, max_bytes=lambda _path: LIMIT, refuse=_refuse
    )

    async def send(message: Message) -> None:
        raise AssertionError("refused")

    for method, path in [("POST", "/translate"), ("GET", "/upload")]:
        scope: Scope = {"type": "http", "method": method, "path": path, "headers": []}
        asyncio.run(middleware(scope, _receive_must_not_be_called, send))
    assert reached == ["POST /translate", "GET /upload"]


# --- through the app --------------------------------------------------------------------


def _pipeline_must_not_run() -> TranslationPipeline:
    raise AssertionError("the route ran")


@pytest.fixture
def client() -> Iterator[TestClient]:
    app.dependency_overrides[get_document_options] = lambda: DocumentOptions(
        limits=DocumentLimits(max_bytes=len(DOCX), max_pages=50, max_blocks=500),
        concurrency=1,
        prefer_docling=False,
    )
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_every_upload_route_is_covered() -> None:
    """A new route taking an `UploadFile` must be added to `UPLOAD_PATHS`."""
    uploads = {
        route.path
        for route in _api_routes(app.routes)
        if any(
            "UploadFile" in repr(hint)
            for hint in get_type_hints(route.endpoint, include_extras=True).values()
        )
    }
    assert uploads == set(UPLOAD_PATHS)


def _api_routes(routes: Iterable[object]) -> Iterator[APIRoute]:
    """Every APIRoute, including those of included routers (the UI pages)."""
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        included = getattr(route, "original_router", None)  # FastAPI's included router
        if included is not None:
            yield from _api_routes(included.routes)


def test_an_oversized_document_is_413_before_the_route(client: TestClient) -> None:
    app.dependency_overrides[get_pipeline] = _pipeline_must_not_run
    too_big = DOCX + b"\0" * (ENVELOPE_BYTES + 1)
    response = client.post(
        "/translate/document",
        files={"file": ("policy.docx", too_big)},
        data={"source_lang": "en", "target_lang": "th"},
    )
    assert response.status_code == 413
    assert response.json()["detail"].startswith("The upload is 1.")


def test_an_oversized_ui_sheet_gets_the_error_panel(client: TestClient) -> None:
    response = client.post(
        "/ui/qa/batch",
        files={"pairs_file": ("pairs.csv", b"x" * (len(DOCX) + ENVELOPE_BYTES + 1))},
        data={"pair": "en-th"},
    )
    assert response.status_code == 413
    assert 'class="panel error"' in response.text
    assert "The file was not accepted" in response.text


def test_an_upload_at_the_limit_is_translated(client: TestClient) -> None:
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository([]),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(ROOT / "src" / "parlance" / "prompts"),
        chat_model=FakeChatModel(),
    )
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    response = client.post(
        "/translate/document",
        files={"file": ("policy.docx", DOCX)},  # exactly max_bytes
        data={"source_lang": "en", "target_lang": "th"},
    )
    assert response.status_code == 200, response.text
