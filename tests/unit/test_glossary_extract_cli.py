"""`parlance glossary extract` and the review guard in the glossary reader (PAR-69)."""

import csv
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parlance import cli
from parlance.glossary import cli as glossary_cli
from parlance.glossary.candidates import CANDIDATE_COLUMNS
from parlance.glossary.importer import GlossaryImportError, read_glossary_csv
from parlance.models import GlossaryTerm

ROOT = Path(__file__).resolve().parents[2]
PAIRS = ROOT / "tests" / "fixtures" / "glossary_extraction" / "pairs.csv"
GLOSSARY_HEADER = (
    "term_id,source_lang,target_lang,source_locale,target_locale,domain,source_term,"
    "target_term,forbidden_variants,notes\n"
)


def _extract(*args: str) -> tuple[int, str]:
    result = CliRunner().invoke(cli.app, ["glossary", "extract", *args])
    return result.exit_code, result.output


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def _by_source(path: Path) -> dict[str, dict[str, str]]:
    return {row["source_term"]: row for row in _rows(path)}


def _existing_glossary(tmp_path: Path) -> Path:
    path = tmp_path / "glossary.csv"
    path.write_text(
        GLOSSARY_HEADER
        + "ins-001,en,th,,,insurance,premium,เบี้ยประกันภัย,,\n"  # same target: skipped
        + "ins-007,en,th,,,insurance,deductible,ค่าเสียหายส่วนแรก,,\n"  # conflict
        + "ins-002,th,en,,,insurance,ผู้ถือกรมธรรม์,policyholder,,\n"  # reverse: skipped
        + "ins-003,en,th,,,travel,grace period,ช่วงผ่อนผัน,,\n",  # other domain: ignored
        encoding="utf-8",
    )
    return path


def test_writes_a_candidates_file_in_the_glossary_format(tmp_path: Path) -> None:
    out = tmp_path / "candidates.csv"
    code, output = _extract(
        str(PAIRS), "--from", "en", "--to", "th", "--domain", "insurance", "--out", str(out)
    )
    assert code == 0, output
    assert "Read 30 en->th pairs in domain 'insurance' (0 flipped" in output
    assert "Wrote 11 candidates" in output
    assert out.read_bytes().startswith(b"\xef\xbb\xbf")  # BOM: Excel shows Thai
    rows = _by_source(out)
    assert list(_rows(out)[0]) == list(CANDIDATE_COLUMNS)
    claim = rows["claim"]
    assert claim["target_term"] == "การเรียกร้องค่าสินไหมทดแทน"
    assert claim["decision"] == ""
    assert claim["domain"] == "insurance"
    assert (claim["source_count"], claim["pair_count"]) == ("9", "6")
    assert claim["alternatives"] == "เคลม (3)"
    assert claim["example_source"] == "A claim must be filed within thirty days."
    assert [row["term_id"] for row in _rows(out)][:2] == ["insurance-001", "insurance-002"]
    # Customer text goes to the file, not to the terminal.
    assert "การเรียกร้อง" not in output
    assert "thirty days" not in output


def test_existing_terms_are_skipped_and_conflicts_keep_the_existing_id(tmp_path: Path) -> None:
    out = tmp_path / "candidates.csv"
    glossary = _existing_glossary(tmp_path)
    code, output = _extract(
        str(PAIRS),
        *("--from", "en", "--to", "th", "--domain", "insurance"),
        *("--glossary-csv", str(glossary), "--id-prefix", "ins", "--out", str(out)),
    )
    assert code == 0, output
    assert "2 skipped as already in the glossary, 1 conflicts with it" in output
    rows = _by_source(out)
    assert "premium" not in rows
    assert "policyholder" not in rows
    assert rows["deductible"]["term_id"] == "ins-007"
    assert rows["deductible"]["existing_target"] == "ค่าเสียหายส่วนแรก"
    assert rows["deductible"]["target_term"] == "ความเสียหายส่วนแรก"
    # New ids continue after the highest ins- number (ins-007).
    new_ids = sorted(r["term_id"] for r in rows.values() if r["existing_target"] == "")
    assert new_ids[0] == "ins-008"
    assert rows["grace period"]["existing_target"] == ""  # the travel entry does not count


def test_rows_in_the_opposite_direction_are_flipped_and_others_left_out(tmp_path: Path) -> None:
    entries = _rows(PAIRS)
    lines = ["source_lang,target_lang,domain,source_text,target_text,origin"]
    writer_rows: list[list[str]] = []
    for index, row in enumerate(entries):
        if index % 2:  # every other pair stored th->en
            writer_rows.append(["th", "en", "insurance", row["target_text"], row["source_text"]])
        else:
            writer_rows.append(["en", "th", "insurance", row["source_text"], row["target_text"]])
    writer_rows.append(["en", "th", "logistics", "The carrier is liable.", "ผู้ขนส่งต้องรับผิด"])
    writer_rows.append(["en", "ja", "insurance", "The premium is due.", "保険料の支払期日です。"])
    path = tmp_path / "mixed.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(lines[0].split(","))
        writer.writerows([[*row, "synthetic"] for row in writer_rows])

    out = tmp_path / "candidates.csv"
    code, output = _extract(
        str(path), "--from", "en", "--to", "th", "--domain", "insurance", "--out", str(out)
    )
    assert code == 0, output
    assert "Read 30 en->th pairs in domain 'insurance' (15 flipped from th->en)" in output
    assert "left out 2 rows" in output
    assert "sum insured" in _by_source(out)


def test_reads_jsonl_and_extracts_the_other_direction(tmp_path: Path) -> None:
    path = tmp_path / "pairs.jsonl"
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in _rows(PAIRS)), encoding="utf-8"
    )
    out = tmp_path / "candidates.csv"
    code, output = _extract(
        str(path), "--from", "th", "--to", "en", "--domain", "insurance", "--out", str(out)
    )
    assert code == 0, output
    assert "(30 flipped from en->th)" in output
    assert _by_source(out)["จำนวนเงินเอาประกันภัย"]["target_term"] == "sum insured"


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("source_lang,target_lang,domain\nen,th,insurance\n", "missing columns"),
        (
            "source_lang,target_lang,domain,source_text,target_text,origin\n"
            "en,xx,insurance,a,b,synthetic\n",
            "pairs.csv:2",
        ),
    ],
)
def test_a_bad_input_file_fails_with_exit_code_1(
    tmp_path: Path, content: str, message: str
) -> None:
    path = tmp_path / "pairs.csv"
    path.write_text(content, encoding="utf-8")
    code, output = _extract(
        str(path),
        "--from",
        "en",
        "--to",
        "th",
        "--domain",
        "insurance",
        "--out",
        str(tmp_path / "c.csv"),
    )
    assert code == 1
    assert message in output
    assert not (tmp_path / "c.csv").exists()


def test_no_matching_pairs_unknown_language_and_existing_out_fail(tmp_path: Path) -> None:
    out = tmp_path / "c.csv"
    code, output = _extract(
        str(PAIRS), "--from", "en", "--to", "th", "--domain", "travel", "--out", str(out)
    )
    assert code == 1
    assert "No pairs" in output
    code, output = _extract(str(PAIRS), "--from", "en", "--to", "xx", "--domain", "insurance")
    assert code == 1
    out.write_text("reviewed", encoding="utf-8")
    code, output = _extract(
        str(PAIRS), "--from", "en", "--to", "th", "--domain", "insurance", "--out", str(out)
    )
    assert code == 1
    assert "--force" in output
    assert out.read_text(encoding="utf-8") == "reviewed"


def _decided(tmp_path: Path, decisions: dict[str, str]) -> Path:
    """A candidates file from the fixture with some rows decided; the rest rejected."""
    out = tmp_path / "candidates.csv"
    code, output = _extract(
        str(PAIRS), "--from", "en", "--to", "th", "--domain", "insurance", "--out", str(out)
    )
    assert code == 0, output
    rows = _rows(out)
    for row in rows:
        row["decision"] = decisions.get(row["source_term"], "reject")
    with out.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(CANDIDATE_COLUMNS), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return out


def test_a_reviewed_file_imports_only_the_accepted_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _decided(tmp_path, {"premium": "accept", "sum insured": " Accept "})
    stored: list[GlossaryTerm] = []

    class FakeRepository:
        def __init__(self, engine: object) -> None:
            pass

        def upsert(self, terms: list[GlossaryTerm]) -> int:
            stored.extend(terms)
            return len(terms)

    monkeypatch.setattr(glossary_cli, "get_engine", lambda: None)
    monkeypatch.setattr(glossary_cli, "PostgresGlossaryRepository", FakeRepository)
    result = CliRunner().invoke(cli.app, ["glossary", "import", str(path)])

    assert result.exit_code == 0, result.output
    assert sorted(t.source_term for t in stored) == [
        "premium",
        "sum insured",
        "จำนวนเงินเอาประกันภัย",
        "เบี้ยประกันภัย",
    ]
    assert "Imported 4 glossary terms" in result.output


def test_an_undecided_row_is_refused_by_import_and_by_glossary_csv(tmp_path: Path) -> None:
    path = _decided(tmp_path, {"premium": "accept", "claim": ""})
    with pytest.raises(GlossaryImportError, match=r"candidates\.csv:\d+: decision is empty"):
        read_glossary_csv(path)

    result = CliRunner().invoke(cli.app, ["glossary", "import", str(path)])
    assert result.exit_code == 1
    assert "decision is empty" in result.output

    result = CliRunner().invoke(
        cli.app,
        ["qa", "--glossary-csv", str(path), "--from", "en", "--to", "th", "premium", "เบี้ย"],
    )
    assert result.exit_code == 1
    assert "decision is empty" in result.output


def test_an_unknown_decision_is_refused(tmp_path: Path) -> None:
    path = _decided(tmp_path, {"premium": "maybe"})
    with pytest.raises(GlossaryImportError, match="decision is 'maybe'"):
        read_glossary_csv(path)


def test_an_all_rejected_file_loads_nothing(tmp_path: Path) -> None:
    assert read_glossary_csv(_decided(tmp_path, {})) == []


REPOSITORY_GLOSSARIES = [
    ROOT / "data" / "glossary.csv",
    ROOT / "tests" / "fixtures" / "logistics_domain" / "glossary.csv",
    ROOT / "data" / "domains" / "software-docs" / "glossary.csv",
    *sorted((ROOT / "data" / "public").glob("*/glossary.csv")),
]


@pytest.mark.parametrize("path", REPOSITORY_GLOSSARIES, ids=lambda path: path.parent.name)
def test_repository_glossaries_have_no_decision_column_and_load_whole(path: Path) -> None:
    rows = _rows(path)
    assert "decision" not in rows[0]
    assert len(read_glossary_csv(path)) == len(rows)
