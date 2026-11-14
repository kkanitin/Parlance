import json
from pathlib import Path

from typer.testing import CliRunner

from parlance import cli

GLOSSARY_CSV = Path(__file__).resolve().parents[2] / "data" / "glossary.csv"


def _qa(*args: str) -> tuple[int, str]:
    result = CliRunner().invoke(cli.app, ["qa", "--glossary-csv", str(GLOSSARY_CSV), *args])
    return result.exit_code, result.output


def test_one_pair_prints_hits_misses_and_forbidden_variants() -> None:
    code, output = _qa(
        "--from", "en", "--to", "th", "The insured must read the policy.", "ผู้เอาประกันภัยต้องอ่านนโยบาย"
    )
    assert code == 0, output
    assert "en-GB->th-TH | 1 segments | 2 terms | term accuracy 50%" in output
    assert "hit     ins-001  insured → ผู้เอาประกันภัย" in output
    assert "missed  ins-004  policy → กรมธรรม์  forbidden: นโยบาย" in output


def test_one_pair_json_is_the_full_report() -> None:
    code, output = _qa(
        "--from", "th", "--to", "en", "โปรดอ่านกรมธรรม์", "Read your policy.", "--json"
    )
    assert code == 0, output
    report = json.loads(output)
    assert report["lang_pair"] == "th-TH->en-GB"
    assert report["report"]["hit"] == ["ins-004~rev"]
    assert report["accuracy"] == 1.0
    assert report["terms"][0]["source_term"] == "กรมธรรม์"


def test_batch_writes_results_and_summary(tmp_path: Path) -> None:
    pairs = tmp_path / "pairs.jsonl"
    rows = [
        {"id": "a", "source": "Read your policy.", "target": "โปรดอ่านนโยบาย"},
        {"id": "b", "source": "Pay the premium on time.", "target": "ชำระเบี้ยประกันภัยตรงเวลา"},
        {"id": "c", "source": "The policy covers you.", "target": "นโยบายนี้คุ้มครองท่าน"},
        {
            "id": "d",
            "source": "ผู้เอาประกันภัยต้องอ่านกรมธรรม์",
            "reference": "The insured must read the policy.",
            "source_lang": "th",
            "target_lang": "en",
        },
    ]
    pairs.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    out = tmp_path / "out"

    code, output = _qa("--file", str(pairs), "--out", str(out))
    assert code == 0, output

    results = [json.loads(line) for line in (out / "results.jsonl").read_text("utf-8").splitlines()]
    assert [r["id"] for r in results] == ["a", "b", "c", "d"]
    assert results[3]["lang_pair"] == "th-TH->en-GB"
    summary = json.loads((out / "summary.json").read_text("utf-8"))
    assert summary["pairs"] == 4
    assert summary["terms_found"] == 5
    assert summary["hits"] == 3
    assert summary["term_accuracy"] == 0.6
    assert summary["forbidden"] == 2
    assert summary["most_missed"][0] == {
        "term_id": "ins-004",
        "source_term": "policy",
        "target_term": "กรมธรรม์",
        "count": 2,
        "forbidden_variant": None,
    }
    assert summary["forbidden_variants"][0]["forbidden_variant"] == "นโยบาย"
    markdown = (out / "summary.md").read_text("utf-8")
    assert "- Term accuracy: 60.0% (3 hit, 2 missed; micro-averaged)" in markdown
    assert "| en-GB->th-TH | 3 | 3 | 33.3% | 2 |" in markdown
    assert "legitimate synonym" in markdown
    assert "Term accuracy: 60.0%" in output
    assert f"Wrote {out}" in output


def test_batch_reads_csv_with_bom_and_default_direction(tmp_path: Path) -> None:
    pairs = tmp_path / "pairs.csv"
    pairs.write_text(
        "﻿id,source_text,target_text\n1,Read your policy.,โปรดอ่านกรมธรรม์\n", encoding="utf-8"
    )
    code, output = _qa("--file", str(pairs), "--out", str(tmp_path / "out"))
    assert code == 0, output
    result = json.loads((tmp_path / "out" / "results.jsonl").read_text("utf-8"))
    assert result["report"]["hit"] == ["ins-004"]


def test_csv_without_a_target_column_is_a_clear_error(tmp_path: Path) -> None:
    pairs = tmp_path / "pairs.csv"
    pairs.write_text("id,source\n1,Read your policy.\n", encoding="utf-8")
    code, output = _qa("--file", str(pairs))
    assert code == 1
    assert "needs a source (or source_text) column and a target" in output
    assert "Traceback" not in output


def test_unknown_language_in_a_row_names_the_line(tmp_path: Path) -> None:
    pairs = tmp_path / "pairs.jsonl"
    good = {"id": "a", "source": "x", "target": "y"}
    bad = {"id": "b", "source": "x", "target": "y", "source_lang": "xx"}
    pairs.write_text(f"{json.dumps(good)}\n{json.dumps(bad)}\n", encoding="utf-8")
    code, output = _qa("--file", str(pairs))
    assert code == 1
    assert f"{pairs}:2:" in output
    assert "No profile for 'xx'" in output


def test_bad_rows_are_clear_errors(tmp_path: Path) -> None:
    pairs = tmp_path / "pairs.jsonl"
    for content, message in [
        ('{"id": "a", "source": "x"}\n', ":1: empty target"),
        ("not json\n", ":1: invalid JSON"),
        (
            '{"id": "a", "source": "x", "target": "y"}\n' * 2,
            ":2: duplicate id 'a'",
        ),
    ]:
        pairs.write_text(content, encoding="utf-8")
        code, output = _qa("--file", str(pairs))
        assert code == 1, content
        assert message in output, output


def test_unsupported_file_type_is_a_clear_error(tmp_path: Path) -> None:
    pairs = tmp_path / "pairs.txt"
    pairs.write_text("hello", encoding="utf-8")
    code, output = _qa("--file", str(pairs))
    assert code == 1
    assert "unsupported file type '.txt'" in output


def test_unknown_language_for_one_pair_is_a_clean_error() -> None:
    code, output = _qa("--from", "xx", "policy", "กรมธรรม์")
    assert code == 2
    assert "No profile for 'xx'" in output
    assert "Traceback" not in output


def test_pair_and_file_together_is_a_usage_error(tmp_path: Path) -> None:
    pairs = tmp_path / "pairs.jsonl"
    pairs.write_text("{}", encoding="utf-8")
    code, output = _qa("--file", str(pairs), "a", "b")
    assert code == 2
    assert "not both" in output


def test_direction_column_sets_the_languages(tmp_path: Path) -> None:
    pairs = tmp_path / "pairs.csv"
    pairs.write_text(
        "id,source,target,direction\n"
        "a,โปรดอ่านกรมธรรม์,Read your policy.,th->en\n"
        "b,Read your policy.,โปรดอ่านกรมธรรม์,en-th\n"
        "c,Read your policy.,โปรดอ่านกรมธรรม์,en-US->th-TH\n",
        encoding="utf-8",
    )
    code, output = _qa("--file", str(pairs), "--out", str(tmp_path / "out"))
    assert code == 0, output
    lines = (tmp_path / "out" / "results.jsonl").read_text("utf-8").splitlines()
    results = [json.loads(line) for line in lines]
    assert [r["lang_pair"] for r in results] == ["th-TH->en-GB", "en-GB->th-TH", "en-US->th-TH"]
    assert [r["report"]["hit"] for r in results] == [["ins-004~rev"], ["ins-004"], ["ins-004"]]


def test_bad_or_conflicting_direction_is_a_clear_error(tmp_path: Path) -> None:
    pairs = tmp_path / "pairs.jsonl"
    for row, message in [
        ({"id": "a", "source": "x", "target": "y", "direction": "english"}, "is not like en->th"),
        (
            {"id": "a", "source": "x", "target": "y", "direction": "th->en", "source_lang": "en"},
            "contradicts source_lang 'en'",
        ),
    ]:
        pairs.write_text(json.dumps(row) + "\n", encoding="utf-8")
        code, output = _qa("--file", str(pairs))
        assert code == 1, row
        assert f"{pairs}:1: direction" in output, output
        assert message in output, output
