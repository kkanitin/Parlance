"""Review page (PAR-100): load a sheet, approve / correct / skip, write to memory.

One in-memory translation memory sits behind both `get_review_memory` and the
pipeline, as in production, so a reviewed segment is retrieved by a later
translation.
"""

import json
import logging
import re
from collections.abc import Iterator
from html import unescape
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from parlance.api.app import app, get_pipeline, get_review_memory
from parlance.api.dependencies import MAX_REVIEW_SEGMENTS
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import TranslationMemoryEntry
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import TranslationPipeline
from parlance.translation_memory.embedder import HashingEmbedder
from parlance.translation_memory.repository import InMemoryTranslationMemoryRepository
from tests.fakes import FakeChatModel

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"

GRACE_EN = "A grace period of thirty days is allowed for payment of each premium."
GRACE_MACHINE = "มีระยะเวลาผ่อนผันสามสิบวันสำหรับการชำระเบี้ยประกันภัยแต่ละงวด"
LAPSE_EN = "The policy lapses if the premium is not paid."
LAPSE_MACHINE = "กรมธรรม์หมดอายุหากไม่ชำระเบี้ย"
LAPSE_CORRECTED = "กรมธรรม์สิ้นผลบังคับหากไม่ชำระเบี้ยประกันภัย"
CLAIM_EN = "Claims must be filed within one year."
CLAIM_MACHINE = "ต้องยื่นค่าสินไหมภายในหนึ่งปี"

SHEET = (
    "source_text,machine_output,target_text\n"
    f"{GRACE_EN},{GRACE_MACHINE},\n"
    f"{LAPSE_EN},{LAPSE_MACHINE},\n"
    f"{CLAIM_EN},{CLAIM_MACHINE},\n"
)


@pytest.fixture
def memory() -> InMemoryTranslationMemoryRepository:
    return InMemoryTranslationMemoryRepository(HashingEmbedder())


@pytest.fixture
def client(memory: InMemoryTranslationMemoryRepository) -> Iterator[TestClient]:
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository([]),
        memory=memory,
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=FakeChatModel(reply=lambda _: "แปลแล้ว"),
    )
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    app.dependency_overrides[get_review_memory] = lambda: memory
    yield TestClient(app)
    app.dependency_overrides.clear()


def _load(
    client: TestClient,
    sheet: str | bytes = SHEET,
    *,
    name: str = "batch.csv",
    reviewer: str = "reviewer-a",
) -> tuple[int, str]:
    content = sheet.encode("utf-8") if isinstance(sheet, str) else sheet
    response = client.post(
        "/ui/review/load",
        data={"reviewer": reviewer, "pair": "en-th", "domain": "insurance"},
        files={"sheet": (name, content, "text/csv")},
    )
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    return response.status_code, response.text


def _step(html: str) -> dict[str, str]:
    """The hidden fields a segment view posts back (batch JSON and index)."""
    fields = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', html))
    return {key: unescape(value) for key, value in fields.items()}


def _decide(client: TestClient, html: str, action: str, target_text: str) -> tuple[int, str]:
    response = client.post(
        "/ui/review/decide", data=_step(html) | {"action": action, "target_text": target_text}
    )
    return response.status_code, response.text


def _skip(client: TestClient, html: str) -> tuple[int, str]:
    response = client.post("/ui/review/skip", data=_step(html) | {"target_text": ""})
    return response.status_code, response.text


def _memory_targets(client: TestClient, text: str) -> list[str]:
    """Targets of the memory examples a full-mode translation from the UI retrieved."""
    response = client.post(
        "/ui/translate", data={"text": text, "pair": "en-th", "mode": "full", "domain": "insurance"}
    )
    assert response.status_code == 200, response.text
    memory_section = response.text.split("Translation memory examples", 1)[1]
    return [unescape(t) for t in re.findall(r'<td lang="th">([^<]*)</td>', memory_section)]


def test_page_renders_the_load_form(client: TestClient) -> None:
    html = client.get("/ui/review").text
    assert 'hx-post="/ui/review/load"' in html
    assert 'hx-encoding="multipart/form-data"' in html
    assert 'name="reviewer"' in html
    assert f"Up to {MAX_REVIEW_SEGMENTS} segments" in html


def test_loading_shows_the_first_segment_side_by_side(client: TestClient) -> None:
    status, html = _load(client)
    assert status == 200
    assert "Segment 1 of 3" in html
    assert f'<div class="segment-text" lang="en">{GRACE_EN}</div>' in html
    assert f'<div class="segment-text" lang="th">{GRACE_MACHINE}</div>' in html
    assert f">{GRACE_MACHINE}</textarea>" in html  # the editable target starts as the MT
    assert "reviewer reviewer-a" in html
    batch = json.loads(_step(html)["batch"])
    assert [s["status"] for s in batch["segments"]] == ["pending"] * 3


def test_approve_and_correct_write_to_memory_and_later_translations_retrieve_them(
    client: TestClient, memory: InMemoryTranslationMemoryRepository
) -> None:
    """The story's acceptance criterion, end to end through the UI."""
    assert _memory_targets(client, GRACE_EN) == []

    _, html = _load(client)
    status, html = _decide(client, html, "approve", GRACE_MACHINE)
    assert status == 200
    assert "Segment 2 of 3" in html
    assert "1 approved" in html
    status, html = _decide(client, html, "correct", LAPSE_CORRECTED)
    assert status == 200
    assert "Segment 3 of 3" in html
    assert "1 corrected" in html
    _, html = _skip(client, html)

    assert "Review finished" in html
    assert '<div class="stat"><b>1</b>Approved</div>' in html
    assert '<div class="stat"><b>1</b>Corrected</div>' in html
    assert '<div class="stat"><b>1</b>Skipped (not written)</div>' in html

    assert _memory_targets(client, GRACE_EN) == [GRACE_MACHINE]
    assert _memory_targets(client, LAPSE_EN) == [LAPSE_CORRECTED]
    stored = {e.source_text: e for e in _entries(memory)}
    assert set(stored) == {GRACE_EN, LAPSE_EN}  # the skipped segment was not written
    approved, corrected = stored[GRACE_EN].review, stored[LAPSE_EN].review
    assert approved is not None
    assert approved.reviewer == "reviewer-a"
    assert approved.action == "approved"
    assert corrected is not None
    assert corrected.action == "corrected"
    assert corrected.machine_output == LAPSE_MACHINE


def _entries(memory: InMemoryTranslationMemoryRepository) -> list[TranslationMemoryEntry]:
    return memory.entries


def test_rejected_decision_stays_on_the_segment_with_the_reason(
    client: TestClient, memory: InMemoryTranslationMemoryRepository
) -> None:
    _, html = _load(client)
    # Approving an edited translation is a correction; write_reviews says so.
    status, html = _decide(client, html, "approve", "แก้ไขแล้ว")
    assert status == 422
    assert "Segment 1 of 3" in html
    assert "Not saved:" in html
    assert "use correct" in html
    assert ">แก้ไขแล้ว</textarea>" in html  # the reviewer's edit is kept
    assert _entries(memory) == []


def test_skipped_segments_are_not_revisited_and_write_nothing(
    client: TestClient, memory: InMemoryTranslationMemoryRepository
) -> None:
    _, html = _load(client)
    for _ in range(3):
        _, html = _skip(client, html)
    assert "Review finished" in html
    assert '<div class="stat"><b>3</b>Skipped (not written)</div>' in html
    assert _entries(memory) == []


def test_reviewing_the_same_source_again_says_it_replaced_the_earlier_review(
    client: TestClient,
) -> None:
    one = f"source_text,machine_output\n{LAPSE_EN},{LAPSE_MACHINE}\n"
    _, html = _load(client, one)
    _decide(client, html, "approve", LAPSE_MACHINE)
    _, html = _load(client, one)
    _, html = _decide(client, html, "correct", LAPSE_CORRECTED)
    assert "1 of the saved segments replaced an earlier review" in html
    assert _memory_targets(client, LAPSE_EN) == [LAPSE_CORRECTED]


def test_sheet_languages_and_jsonl_are_used(client: TestClient) -> None:
    row = {"source_text": "ผู้เอาประกันภัย", "machine_output": "the insured"}
    sheet = json.dumps(row | {"source_lang": "th", "target_lang": "en"}, ensure_ascii=False)
    status, html = _load(client, sheet + "\n", name="batch.jsonl")
    assert status == 200
    assert "th→en" in html
    assert '<div class="segment-text" lang="th">ผู้เอาประกันภัย</div>' in html


FACT_PANEL = "Check these numbers, amounts, IDs and dates"
PREMIUM_EN = "The premium is 12,500 baht."
PREMIUM_WRONG_DIGIT = "เบี้ยประกันภัย 12,600 บาท"
PREMIUM_ROW = f'"{PREMIUM_EN}","{PREMIUM_WRONG_DIGIT}"'  # quoted: the amounts hold commas


def test_fact_mismatch_is_shown_above_the_decision_buttons(client: TestClient) -> None:
    """PAR-162: the reviewer sees the wrong number before approving."""
    sheet = f"source_text,machine_output\n{GRACE_EN},{GRACE_MACHINE}\n{PREMIUM_ROW}\n"
    status, html = _load(client, sheet)
    assert status == 200
    assert FACT_PANEL not in html  # spelled-out "thirty days" agrees with สามสิบวัน

    status, html = _skip(client, html)
    assert status == 200
    assert "Segment 2 of 2" in html
    panel = html.split(FACT_PANEL, 1)[1]
    assert panel.index("<li>12,500 baht is in the source but not in the translation</li>") < (
        panel.index('class="actions decide"')
    )
    assert "<li>12,600 บาท is in the translation but not in the source</li>" in panel


def test_rejected_decision_keeps_the_fact_mismatch(client: TestClient) -> None:
    sheet = f"source_text,machine_output\n{PREMIUM_ROW}\n"
    _, html = _load(client, sheet)
    status, html = _decide(client, html, "approve", "something else")
    assert status == 422
    assert "Not saved:" in html
    assert FACT_PANEL in html


@pytest.mark.parametrize(
    "sheet",
    [
        SHEET,  # every row's facts agree
        f'source_text,machine_output\n"{PREMIUM_EN}",\n',  # no machine output to check
    ],
    ids=["facts-agree", "no-machine-output"],
)
def test_no_fact_panel_when_nothing_disagrees(client: TestClient, sheet: str) -> None:
    status, html = _load(client, sheet)
    assert status == 200
    for _ in range(sheet.count("\n") - 1):
        assert FACT_PANEL not in html
        status, html = _skip(client, html)
        assert status == 200
    assert "Segment" not in html  # reached the summary: every segment was seen


def test_unknown_language_shows_the_segment_without_a_fact_check(client: TestClient) -> None:
    row = {"source_text": PREMIUM_EN, "machine_output": "12,600", "target_lang": "xx"}
    status, html = _load(client, json.dumps(row) + "\n", name="batch.jsonl")
    assert status == 200
    assert "en→xx" in html
    assert FACT_PANEL not in html


def test_rows_without_source_are_reported_and_left_out(client: TestClient) -> None:
    sheet = SHEET + ",ไม่มีต้นฉบับ,\n"
    status, html = _load(client, sheet)
    assert status == 200
    assert "Segment 1 of 3" in html
    assert "line 5: no source_text, left out" in html


@pytest.mark.parametrize(
    ("sheet", "name", "reviewer", "message"),
    [
        (SHEET, "batch.xlsx", "r", "expected a .csv or .jsonl file"),
        ("source_text,notes\nx,y\n", "batch.csv", "r", "needs a source_text column"),
        ("source_text,machine_output\n", "batch.csv", "r", "has no segments to review"),
        (SHEET, "batch.csv", "   ", "Enter your name as the reviewer"),
        (
            "source_text,machine_output\nข้อความ,text\n".encode("cp874"),
            "batch.csv",
            "r",
            "is not UTF-8 text",
        ),
    ],
)
def test_unloadable_sheets_are_readable_messages(
    client: TestClient, sheet: str | bytes, name: str, reviewer: str, message: str
) -> None:
    status, html = _load(client, sheet, name=name, reviewer=reviewer)
    assert status == 422
    assert 'role="alert"' in html
    assert message in html


def test_too_many_segments(client: TestClient) -> None:
    rows = "".join(f"Segment {i}.,ส่วน {i}\n" for i in range(MAX_REVIEW_SEGMENTS + 1))
    status, html = _load(client, "source_text,machine_output\n" + rows)
    assert status == 422
    assert f"load at most {MAX_REVIEW_SEGMENTS}" in html


@pytest.mark.parametrize("batch", ["not json", '{"name": "x"}'])
def test_damaged_batch_is_a_readable_message(client: TestClient, batch: str) -> None:
    response = client.post(
        "/ui/review/skip", data={"batch": batch, "index": "0", "target_text": ""}
    )
    assert response.status_code == 422
    assert "Load the sheet again" in response.text


def test_index_out_of_range_is_a_readable_message(client: TestClient) -> None:
    _, html = _load(client)
    response = client.post("/ui/review/skip", data=_step(html) | {"index": "7"})
    assert response.status_code == 422
    assert "Load the sheet again" in response.text


class _DownMemory(InMemoryTranslationMemoryRepository):
    def save_reviewed(self, entries: object) -> list[object]:  # type: ignore[override]
        raise OperationalError(f"INSERT ... ({LAPSE_CORRECTED})", {}, Exception("down"))


def test_memory_outage_is_a_readable_message_and_logs_no_text(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    _, html = _load(client)
    app.dependency_overrides[get_review_memory] = lambda: _DownMemory(HashingEmbedder())
    with caplog.at_level(logging.INFO):
        status, html = _decide(client, html, "correct", LAPSE_CORRECTED)
    assert status == 503
    assert "Translation memory is not available" in html
    assert LAPSE_CORRECTED not in caplog.text
    assert GRACE_EN not in caplog.text
    assert "OperationalError" in caplog.text


def test_loading_and_skipping_never_open_the_memory(client: TestClient) -> None:
    """Only a decision needs the memory: a page that cannot write still loads."""

    def _not_built() -> None:
        raise AssertionError("memory opened")

    app.dependency_overrides[get_review_memory] = _not_built
    assert client.get("/ui/review").status_code == 200
    _, html = _load(client)
    status, _ = _skip(client, html)
    assert status == 200


def test_reviewed_text_is_html_escaped(client: TestClient) -> None:
    sheet = 'source_text,machine_output\n"<script>alert(1)</script>",x\n'
    _, html = _load(client, sheet)
    assert "<script>alert(1)" not in html
