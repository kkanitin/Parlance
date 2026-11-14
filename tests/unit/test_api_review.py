"""``POST /review`` (PAR-62): write-back over the API, read back by ``POST /translate``."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from parlance.api.app import MAX_REVIEW_SEGMENTS, app, get_pipeline, get_review_memory
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import TranslationMemoryEntry
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import TranslationPipeline
from parlance.translation_memory.embedder import HashingEmbedder
from parlance.translation_memory.repository import InMemoryTranslationMemoryRepository
from tests.fakes import FakeChatModel

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"

GRACE_EN = "If the premium is not paid within the grace period, the policy lapses."
GRACE_TH = "หากไม่ชำระเบี้ยประกันภัยภายในระยะเวลาผ่อนผัน กรมธรรม์จะสิ้นผลบังคับ"
MACHINE_TH = "ถ้าไม่จ่ายเบี้ยในช่วงผ่อนผัน กรมธรรม์จะหมดอายุ"
FLOOD_TH = "ผู้รับประกันภัยจะชดใช้ค่าสินไหมทดแทนสำหรับความเสียหายที่เกิดจากอุทกภัย"
FLOOD_EN = "The insurer shall indemnify the insured for loss caused by flood."


@pytest.fixture
def memory() -> InMemoryTranslationMemoryRepository:
    return InMemoryTranslationMemoryRepository(HashingEmbedder())


@pytest.fixture
def client(memory: InMemoryTranslationMemoryRepository) -> Iterator[TestClient]:
    """The pipeline reads the same repository that `/review` writes to, as in production."""
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository([]),
        memory=memory,
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=FakeChatModel(reply=lambda _: MACHINE_TH),
    )
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    app.dependency_overrides[get_review_memory] = lambda: memory
    yield TestClient(app)
    app.dependency_overrides.clear()


def _segment(**overrides: object) -> dict[str, object]:
    return {
        "action": "correct",
        "source_text": GRACE_EN,
        "target_text": GRACE_TH,
        "machine_output": MACHINE_TH,
        "source_lang": "en",
        "target_lang": "th",
        "reviewer": "reviewer-a",
        "request_id": "req-1",
    } | overrides


def _memory_matches(
    client: TestClient, text: str, source: str, target: str
) -> list[dict[str, Any]]:
    """The memory examples a full-mode ``POST /translate`` put in its prompt."""
    response = client.post(
        "/translate",
        json={"text": text, "source_lang": source, "target_lang": target, "mode": "full"},
    )
    assert response.status_code == 200, response.text
    matches: list[dict[str, Any]] = response.json()["memory"]
    return matches


def test_review_then_translate_returns_the_reviewed_translation_as_memory_match(
    client: TestClient,
) -> None:
    assert _memory_matches(client, GRACE_EN, "en", "th") == []

    response = client.post("/review", json={"segments": [_segment()]})
    assert response.status_code == 200, response.text
    assert response.json() == {
        "results": [{"index": 0, "status": "written", "reason": None, "action": "corrected"}],
        "written": 1,
        "updated": 0,
        "rejected": 0,
    }

    [match] = _memory_matches(client, GRACE_EN, "en", "th")
    assert match == {"source_text": GRACE_EN, "target_text": GRACE_TH, "score": 1.0}


def test_review_th_en_approval_is_retrieved(client: TestClient) -> None:
    approve = _segment(
        action="approve",
        source_text=FLOOD_TH,
        target_text=None,
        machine_output=FLOOD_EN,
        source_lang="th",
        target_lang="en",
    )
    body = client.post("/review", json={"segments": [approve]}).json()
    assert body["results"][0]["action"] == "approved"
    [match] = _memory_matches(client, FLOOD_TH, "th", "en")
    assert match["target_text"] == FLOOD_EN


def test_second_review_of_the_same_segment_is_an_update(
    client: TestClient, memory: InMemoryTranslationMemoryRepository
) -> None:
    client.post("/review", json={"segments": [_segment(target_text="ฉบับแรก")]})
    body = client.post("/review", json={"segments": [_segment(reviewer="reviewer-b")]}).json()
    assert body["results"][0]["status"] == "updated"
    assert (body["written"], body["updated"]) == (0, 1)
    [entry] = memory.entries
    assert entry.target_text == GRACE_TH
    assert entry.review is not None
    assert entry.review.reviewer == "reviewer-b"


def test_rejected_segments_are_reported_and_the_rest_written(
    client: TestClient, memory: InMemoryTranslationMemoryRepository
) -> None:
    segments = [
        _segment(target_text=MACHINE_TH),  # correction equal to machine output
        _segment(source_text=FLOOD_EN, target_text=FLOOD_TH, machine_output=None),
        _segment(source_lang="xx"),
    ]
    response = client.post("/review", json={"segments": segments})
    assert response.status_code == 200
    body = response.json()
    assert [r["status"] for r in body["results"]] == ["rejected", "written", "rejected"]
    assert "use approve" in body["results"][0]["reason"]
    assert "No profile" in body["results"][2]["reason"]
    assert (body["written"], body["updated"], body["rejected"]) == (1, 0, 2)
    assert [e.source_text for e in memory.entries] == [FLOOD_EN]


@pytest.mark.parametrize(
    "payload",
    [
        {"segments": []},
        {"segments": [_segment(action="publish")]},
        {"segments": [{"action": "approve", "source_text": "x"}]},  # no languages or reviewer
        {"segments": [_segment()] * (MAX_REVIEW_SEGMENTS + 1)},
    ],
)
def test_malformed_requests_are_422_and_write_nothing(
    client: TestClient, memory: InMemoryTranslationMemoryRepository, payload: object
) -> None:
    assert client.post("/review", json=payload).status_code == 422
    assert memory.entries == []


class _UnavailableMemory(InMemoryTranslationMemoryRepository):
    def save_reviewed(self, entries: object) -> list[object]:  # type: ignore[override]
        raise OperationalError("INSERT", {}, ConnectionError("connection refused"))


def test_database_outage_is_503_without_details(client: TestClient) -> None:
    app.dependency_overrides[get_review_memory] = lambda: _UnavailableMemory(HashingEmbedder())
    response = client.post("/review", json={"segments": [_segment()]})
    assert response.status_code == 503
    assert response.json()["detail"] == "Translation memory unavailable"


def test_reviewed_entries_survive_alongside_imported_ones(
    client: TestClient, memory: InMemoryTranslationMemoryRepository
) -> None:
    imported = TranslationMemoryEntry(
        source_lang="en",
        target_lang="th",
        source_locale="en-GB",
        target_locale="th-TH",
        domain="insurance",
        source_text=GRACE_EN,
        target_text=MACHINE_TH,
        origin="public",
    )
    memory.add([imported])
    client.post("/review", json={"segments": [_segment()]})
    matches = _memory_matches(client, GRACE_EN, "en", "th")
    assert [m["target_text"] for m in matches] == [GRACE_TH]
