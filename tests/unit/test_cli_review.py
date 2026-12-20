"""``parlance review approve|correct|import`` (PAR-61), against an in-memory repository."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parlance.cli import app
from parlance.commands import translation_memory as review_cli
from parlance.models import LangPair
from parlance.translation_memory.embedder import HashingEmbedder
from parlance.translation_memory.repository import InMemoryTranslationMemoryRepository

GRACE_EN = "If the premium is not paid within the grace period, the policy lapses."
GRACE_TH = "หากไม่ชำระเบี้ยประกันภัยภายในระยะเวลาผ่อนผัน กรมธรรม์จะสิ้นผลบังคับ"
MACHINE_TH = "ถ้าไม่จ่ายเบี้ยในช่วงผ่อนผัน กรมธรรม์จะหมดอายุ"
FLOOD_EN = "The insurer shall indemnify the insured for loss caused by flood."
FLOOD_TH = "ผู้รับประกันภัยจะชดใช้ค่าสินไหมทดแทนสำหรับความเสียหายที่เกิดจากอุทกภัย"

runner = CliRunner()


@pytest.fixture
def memory(monkeypatch: pytest.MonkeyPatch) -> InMemoryTranslationMemoryRepository:
    repository = InMemoryTranslationMemoryRepository(HashingEmbedder())
    monkeypatch.setattr(review_cli, "open_memory", lambda: repository)
    return repository


def test_approve_stores_the_segment(
    memory: InMemoryTranslationMemoryRepository, en_th: LangPair
) -> None:
    result = runner.invoke(
        app, ["review", "approve", GRACE_EN, "--target", GRACE_TH, "--reviewer", "a"]
    )
    assert result.exit_code == 0, result.output
    assert "Stored the approved translation" in result.output
    [entry] = memory.entries
    assert entry.review is not None
    assert entry.review.action == "approved"
    assert [m.target_text for m in memory.search(en_th, "insurance", GRACE_EN, 3)] == [GRACE_TH]


def test_correct_th_en_then_correct_again_replaces_it(
    memory: InMemoryTranslationMemoryRepository, th_en: LangPair
) -> None:
    base = ["review", "correct", FLOOD_TH, "--from", "th", "--to", "en", "--reviewer", "a"]
    first = runner.invoke(app, [*base, "--target", "The insurer pays for flood."])
    assert first.exit_code == 0, first.output
    second = runner.invoke(app, [*base, "--target", FLOOD_EN, "--machine-output", "Flood paid."])
    assert second.exit_code == 0, second.output
    assert "Replaced the earlier review with the corrected translation" in second.output
    [entry] = memory.entries
    assert entry.target_text == FLOOD_EN
    assert entry.review is not None
    assert entry.review.machine_output == "Flood paid."
    assert [m.target_text for m in memory.search(th_en, "insurance", FLOOD_TH, 3)] == [FLOOD_EN]


def test_correction_equal_to_machine_output_is_rejected(
    memory: InMemoryTranslationMemoryRepository,
) -> None:
    arguments = ["--target", MACHINE_TH, "--machine-output", MACHINE_TH, "--reviewer", "a"]
    result = runner.invoke(app, ["review", "correct", GRACE_EN, *arguments])
    assert result.exit_code == 1
    assert "use approve" in result.output
    assert memory.entries == []


def _csv(path: Path, rows: list[list[str]]) -> Path:
    header = "source_text,machine_output,target_text,action,reviewer,source_lang,target_lang\n"
    lines = [",".join(f'"{v}"' for v in row) for row in rows]
    path.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_batch_writes_decided_rows_and_reports_the_rest_by_line(
    tmp_path: Path, memory: InMemoryTranslationMemoryRepository, en_th: LangPair
) -> None:
    sheet = _csv(
        tmp_path / "reviewed.csv",
        [
            [GRACE_EN, MACHINE_TH, GRACE_TH, "", "", "", ""],  # 2: corrected (target differs)
            [FLOOD_EN, FLOOD_TH, FLOOD_TH, "", "b", "", ""],  # 3: approved (target = machine)
            ["Premiums are due monthly.", "ชำระรายเดือน", "", "", "", "", ""],  # 4: blank, skipped
            ["Claims are paid.", "จ่าย", "", "approve", "", "", ""],  # 5: approve machine output
            ["Office hours.", "เวลาทำการ", "", "skip", "", "", ""],  # 6: skipped on purpose
            ["Bad action.", "x", "y", "maybe", "", "", ""],  # 7: rejected
            ["Unknown language.", "x", "y", "correct", "", "xx", ""],  # 8: rejected
            ["No machine output.", "", "ไม่มี", "", "", "", ""],  # 9: rejected, cannot infer
        ],
    )
    result = runner.invoke(
        app, ["review", "import", str(sheet), "--reviewer", "a", "--from", "en", "--to", "th"]
    )
    assert result.exit_code == 1, result.output  # rows were rejected
    assert "2 approved, 1 corrected (3 new, 0 updated), 2 skipped, 3 rejected" in result.output
    assert "line 4: skipped (no decision)" in result.output
    assert "line 6: skipped (action is skip)" in result.output
    assert "line 7: rejected: unknown action 'maybe'" in result.output
    assert "line 8: rejected: No profile for 'xx'" in result.output
    assert "line 9: rejected: action is blank and there is no machine_output" in result.output

    stored = {e.source_text: e for e in memory.entries}
    assert set(stored) == {GRACE_EN, FLOOD_EN, "Claims are paid."}
    grace, flood = stored[GRACE_EN], stored[FLOOD_EN]
    assert grace.review is not None
    assert flood.review is not None
    assert (grace.target_text, grace.review.action) == (GRACE_TH, "corrected")
    assert (flood.review.action, flood.review.reviewer) == ("approved", "b")
    assert stored["Claims are paid."].target_text == "จ่าย"
    assert [m.target_text for m in memory.search(en_th, "insurance", GRACE_EN, 3)] == [GRACE_TH]


def test_batch_jsonl_without_problems_exits_zero_and_counts_updates(
    tmp_path: Path, memory: InMemoryTranslationMemoryRepository
) -> None:
    sheet = tmp_path / "reviewed.jsonl"
    rows = [
        {"source_text": GRACE_EN, "machine_output": MACHINE_TH, "target_text": MACHINE_TH},
        {"source_text": GRACE_EN, "machine_output": MACHINE_TH, "target_text": GRACE_TH},
    ]
    sheet.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    result = runner.invoke(
        app,
        ["review", "import", str(sheet), "--reviewer", "a", "--from", "en", "--to", "th"],
    )
    assert result.exit_code == 0, result.output
    assert "1 approved, 1 corrected (1 new, 1 updated), 0 skipped, 0 rejected" in result.output
    assert [e.target_text for e in memory.entries] == [GRACE_TH]


def test_batch_reports_bad_json_and_missing_reviewer(
    tmp_path: Path, memory: InMemoryTranslationMemoryRepository
) -> None:
    sheet = tmp_path / "reviewed.jsonl"
    good = {
        "source_text": GRACE_EN,
        "target_text": GRACE_TH,
        "action": "correct",
        "reviewer": "a",
        "source_lang": "en",
        "target_lang": "th",
    }
    sheet.write_text(
        "{not json\n"
        + json.dumps({**good, "reviewer": ""}, ensure_ascii=False)
        + "\n\n"
        + json.dumps(good, ensure_ascii=False)
        + "\n[1, 2]\n",
        encoding="utf-8",
    )
    result = runner.invoke(app, ["review", "import", str(sheet)])
    assert result.exit_code == 1
    assert "0 approved, 1 corrected (1 new, 0 updated), 0 skipped, 3 rejected" in result.output
    assert "line 1: rejected: invalid JSON" in result.output
    assert "line 2: rejected: missing or invalid reviewer" in result.output
    assert "line 5: rejected: expected a JSON object" in result.output
    assert len(memory.entries) == 1


@pytest.mark.parametrize(
    ("name", "content", "message"),
    [
        ("sheet.csv", "source_text,notes\nx,y\n", "needs a source_text column"),
        ("sheet.txt", "x", "expected a .csv or .jsonl file"),
    ],
)
def test_unreadable_file_writes_nothing(
    tmp_path: Path,
    memory: InMemoryTranslationMemoryRepository,
    name: str,
    content: str,
    message: str,
) -> None:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    result = runner.invoke(app, ["review", "import", str(path), "--reviewer", "a"])
    assert result.exit_code == 1
    assert message in result.output
    assert memory.entries == []
