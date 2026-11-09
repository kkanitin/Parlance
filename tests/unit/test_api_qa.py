import logging
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from parlance.api.app import MAX_QA_PAIRS, app, get_glossary
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, LangPair

PAIR = {
    "source_text": "The insured must read the policy.",
    "target_text": "ผู้เอาประกันภัยต้องอ่านนโยบาย",
    "source_lang": "en",
    "target_lang": "th",
    "domain": "insurance",
}


@pytest.fixture
def client(glossary_terms: list[GlossaryTerm]) -> Iterator[TestClient]:
    glossary = InMemoryGlossaryRepository(glossary_terms + reverse_terms(glossary_terms))
    app.dependency_overrides[get_glossary] = lambda: glossary
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_one_pair_returns_its_report(client: TestClient) -> None:
    response = client.post("/qa", json=PAIR)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["lang_pair"] == "en-GB->th-TH"
    assert body["report"] == {
        "hit": ["ins-001"],
        "missed": ["ins-004"],
        "forbidden_used": ["ins-004"],
    }
    assert body["accuracy"] == 0.5
    policy = next(t for t in body["terms"] if t["term_id"] == "ins-004")
    assert policy["status"] == "missed"
    assert policy["forbidden_variant"] == "นโยบาย"


def test_batch_returns_reports_in_order_and_a_summary(client: TestClient) -> None:
    th_en = {
        "id": "b",
        "source_text": "โปรดอ่านกรมธรรม์",
        "target_text": "Read your policy.",
        "source_lang": "th",
        "target_lang": "en",
    }
    response = client.post("/qa", json={"pairs": [{**PAIR, "id": "a"}, th_en]})
    assert response.status_code == 200, response.text
    body = response.json()
    assert [r["id"] for r in body["results"]] == ["a", "b"]
    assert body["results"][1]["lang_pair"] == "th-TH->en-GB"
    assert body["summary"]["pairs"] == 2
    assert body["summary"]["terms_found"] == 3
    assert body["summary"]["term_accuracy"] == pytest.approx(2 / 3)
    assert body["summary"]["forbidden"] == 1


def test_unknown_language_is_422(client: TestClient) -> None:
    response = client.post("/qa", json={**PAIR, "source_lang": "xx"})
    assert response.status_code == 422
    assert "No profile for 'xx'" in response.json()["detail"]


def test_unknown_language_in_a_batch_names_the_pair(client: TestClient) -> None:
    response = client.post("/qa", json={"pairs": [PAIR, {**PAIR, "target_lang": "xx"}]})
    assert response.status_code == 422
    assert response.json()["detail"].startswith("pairs[1]: No profile for 'xx'")


def test_too_large_batch_is_422(client: TestClient) -> None:
    response = client.post("/qa", json={"pairs": [PAIR] * (MAX_QA_PAIRS + 1)})
    assert response.status_code == 422
    assert "at most 500" in response.text


def test_empty_target_is_422(client: TestClient) -> None:
    assert client.post("/qa", json={**PAIR, "target_text": ""}).status_code == 422


class DownGlossary:
    def terms_for(self, pair: LangPair, domain: str) -> list[GlossaryTerm]:
        raise OperationalError("SELECT ... WHERE text = %(x)s", {"x": "secret"}, Exception("down"))

    def upsert(self, terms: object) -> int:
        return 0


def test_glossary_outage_is_503_without_details(caplog: pytest.LogCaptureFixture) -> None:
    app.dependency_overrides[get_glossary] = DownGlossary
    try:
        with caplog.at_level(logging.INFO):
            response = TestClient(app).post("/qa", json=PAIR)
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 503
    assert response.json() == {"detail": "Glossary unavailable"}
    assert "secret" not in caplog.text
    assert PAIR["source_text"] not in caplog.text
    assert PAIR["target_text"] not in caplog.text


def test_qa_is_in_the_openapi_schema(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    assert "post" in schema["paths"]["/qa"]
    assert "TerminologyQaRequest" in schema["components"]["schemas"]
    assert "QaBatchResponse" in schema["components"]["schemas"]
