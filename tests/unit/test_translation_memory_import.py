import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parlance.cli import app
from parlance.translation_memory.importer import (
    TranslationMemoryImportError,
    read_memory_file,
    reverse_entries,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "data" / "translation_memory.csv"
HEADER = "source_lang,target_lang,domain,source_text,target_text,origin\n"


def test_fixture_is_synthetic_and_parses() -> None:
    entries = read_memory_file(FIXTURE)
    assert len(entries) == 12
    assert {e.origin for e in entries} == {"synthetic"}
    assert {(e.source_locale, e.target_locale) for e in entries} == {("en-GB", "th-TH")}


def test_csv_defaults_locales_and_collapses_whitespace(tmp_path: Path) -> None:
    path = tmp_path / "tm.csv"
    path.write_text(
        HEADER + "EN,th,insurance,  The claim   is paid. ,จ่ายแล้ว,public\n", encoding="utf-8"
    )
    [entry] = read_memory_file(path)
    assert entry.source_lang == "en"
    assert (entry.source_locale, entry.target_locale) == ("en-GB", "th-TH")
    assert entry.source_text == "The claim is paid."


def test_jsonl_with_explicit_locales_and_duplicates(tmp_path: Path) -> None:
    row = {
        "source_lang": "th",
        "target_lang": "en",
        "source_locale": "th-TH",
        "target_locale": "en-US",
        "domain": "insurance",
        "source_text": "จ่ายแล้ว",
        "target_text": "Paid.",
        "origin": "synthetic",
    }
    path = tmp_path / "tm.jsonl"
    path.write_text(f"{json.dumps(row)}\n\n{json.dumps(row)}\n", encoding="utf-8")
    [entry] = read_memory_file(path)
    assert entry.target_locale == "en-US"


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (HEADER + "en,th,insurance,,จ่าย,public\n", "tm.csv:2: empty or missing ['source_text']"),
        (HEADER + "en,th,insurance,Paid.,จ่าย,client\n", "tm.csv:2:"),
        (HEADER + "en,xx,insurance,Paid.,จ่าย,public\n", "tm.csv:2:"),
        ("source_lang,target_lang\nen,th\n", "missing columns"),
    ],
)
def test_bad_rows_name_the_line(tmp_path: Path, content: str, message: str) -> None:
    path = tmp_path / "tm.csv"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(TranslationMemoryImportError, match=re.escape(message)):
        read_memory_file(path)


def test_unsupported_extension(tmp_path: Path) -> None:
    path = tmp_path / "tm.txt"
    path.write_text("x", encoding="utf-8")
    with pytest.raises(TranslationMemoryImportError, match=r"expected a \.csv or \.jsonl"):
        read_memory_file(path)


def test_reverse_entries_swap_direction() -> None:
    [entry] = read_memory_file(FIXTURE)[:1]
    [reverse] = reverse_entries([entry])
    assert (reverse.source_lang, reverse.target_lang) == ("th", "en")
    assert (reverse.source_locale, reverse.target_locale) == ("th-TH", "en-GB")
    assert (reverse.source_text, reverse.target_text) == (entry.target_text, entry.source_text)


def test_cli_reports_bad_row_without_traceback(tmp_path: Path) -> None:
    path = tmp_path / "tm.csv"
    path.write_text(HEADER + "en,th,insurance,Paid.,จ่าย,client\n", encoding="utf-8")
    result = CliRunner().invoke(app, ["memory", "import", str(path)])
    assert result.exit_code == 1
    assert "tm.csv:2:" in result.output
    assert "Traceback" not in result.output
