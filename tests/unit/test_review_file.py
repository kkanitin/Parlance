"""Reading reviewed sheets from a file (CLI) and from text (UI upload)."""

from pathlib import Path

import pytest

from parlance.translation_memory.review_file import (
    BOM,
    ReviewFileError,
    read_review_file,
    read_sheet_rows,
)

CSV = "source_text,machine_output,target_text\nThe policy lapses.,กรมธรรม์หมดอายุ,กรมธรรม์สิ้นผลบังคับ\n"


def test_csv_text_with_excel_bom() -> None:
    rows = read_sheet_rows("reviewed.csv", BOM + CSV)
    assert rows == [
        (
            2,
            {
                "source_text": "The policy lapses.",
                "machine_output": "กรมธรรม์หมดอายุ",
                "target_text": "กรมธรรม์สิ้นผลบังคับ",
            },
        )
    ]


def test_jsonl_text_reports_bad_lines() -> None:
    text = '{"source_text": "a", "machine_output": "b"}\n\nnot json\n[1]\n'
    rows = read_sheet_rows("batch.JSONL", text)
    assert rows[0] == (1, {"source_text": "a", "machine_output": "b"})
    assert rows[1][0] == 3
    assert str(rows[1][1]).startswith("invalid JSON")
    assert rows[2] == (4, "expected a JSON object")


@pytest.mark.parametrize(
    ("name", "text", "message"),
    [
        ("sheet.xlsx", CSV, "expected a .csv or .jsonl file"),
        ("sheet.csv", "source_text,notes\nx,y\n", "needs a source_text column"),
    ],
)
def test_unreadable_sheets(name: str, text: str, message: str) -> None:
    with pytest.raises(ReviewFileError, match=message):
        read_sheet_rows(name, text)


def test_file_and_text_give_the_same_decisions(tmp_path: Path) -> None:
    path = tmp_path / "reviewed.csv"
    path.write_text(BOM + CSV, encoding="utf-8")
    rows = read_review_file(path, {"reviewer": "r", "source_lang": "en", "target_lang": "th"})
    assert len(rows) == 1
    assert rows[0].line == 2
    assert rows[0].decision is not None
    assert rows[0].decision.action == "correct"
