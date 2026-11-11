"""UI pages served by the API app (ADR 0009). No pipeline or model is built."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from parlance.api.app import app, get_pipeline, get_review_memory


def _not_built() -> None:
    raise AssertionError("a UI page must not build a back-end it does not use")


@pytest.fixture
def client() -> Iterator[TestClient]:
    app.dependency_overrides[get_pipeline] = _not_built
    app.dependency_overrides[get_review_memory] = _not_built
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_root_redirects_to_ui(client: TestClient) -> None:
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/ui"


def test_home_page_is_utf8_html_with_thai_intact(client: TestClient) -> None:
    response = client.get("/ui")
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert '<meta charset="utf-8">' in response.text
    assert '<p lang="th">แปลเอกสารไทยและอังกฤษ' in response.text
    assert "Insurance is the best-supported" in response.text
    assert "for Thai and English insurance documents" not in response.text


def test_home_page_links_vendored_assets(client: TestClient) -> None:
    html = client.get("/ui").text
    assert "/ui/static/vendor/htmx.min.js" in html
    assert "/ui/static/app.css" in html


@pytest.mark.parametrize(
    ("path", "content_type"),
    [("vendor/htmx.min.js", "javascript"), ("app.css", "text/css")],
)
def test_static_assets_are_served_locally(client: TestClient, path: str, content_type: str) -> None:
    response = client.get(f"/ui/static/{path}")
    assert response.status_code == 200
    assert content_type in response.headers["content-type"]


def test_ui_routes_stay_out_of_the_openapi_schema(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    assert "/ui" not in paths
    assert "/" not in paths
