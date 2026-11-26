"""`parlance facts` (PAR-161): fact check existing translations, one pair or a batch."""

import json
import re
from pathlib import Path

import pytest
import typer.rich_utils
from typer.testing import CliRunner

from parlance import cli
from parlance.config import Settings
from parlance.fact_check import cli as fact_check_cli

TEST_SET = Path(__file__).resolve().parents[2] / "data" / "public" / "v0.2" / "test_set.jsonl"
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _facts(*args: str) -> tuple[int, str]:
    result = CliRunner().invoke(cli.app, ["facts", *args])
    # Typer forces coloured output when GITHUB_ACTIONS is set; compare plain text.
    return result.exit_code, ANSI.sub("", result.output)


def _raw(*args: str) -> str:
    return CliRunner().invoke(cli.app, ["facts", *args]).output


@pytest.fixture(params=[False, True], ids=["local", "ci"])
def ci(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> bool:
    """Run as locally and as CI runs it: Typer reads GITHUB_ACTIONS once, at import, and
    then forces Rich colour (`typer.rich_utils.FORCE_TERMINAL`), so patch that."""
    monkeypatch.setattr(typer.rich_utils, "FORCE_TERMINAL", True if request.param else None)
    return bool(request.param)


def test_wrong_digit_is_missing_and_extra() -> None:
    code, output = _facts(
        "--from", "en", "--to", "th", "The premium is 12,500 baht.", "เบี้ยประกันภัย 12,600 บาท"
    )
    assert code == 0, output
    assert "en-GB->th-TH | 1 fact in source | 2 issues" in output
    assert "missing  12,500 baht is in the source but not in the translation" in output
    assert "extra    12,600 บาท is in the translation but not in the source" in output


def test_buddhist_era_year_left_unconverted_is_a_calendar_issue() -> None:
    code, output = _facts("Cover starts on 1 January 2024.", "ความคุ้มครองเริ่มวันที่ 1 มกราคม 2024")
    assert code == 0, output
    assert "calendar" in output
    assert "Buddhist Era (2567)" in output


def test_dropped_amount_is_missing() -> None:
    code, output = _facts(
        "--from",
        "th",
        "--to",
        "en",
        "ปรับไม่เกินห้าแสนบาท และปรับอีกวันละหนึ่งหมื่นบาท",
        "a fine not exceeding Baht 500,000",
    )
    assert code == 0, output
    assert "th-TH->en-GB" in output
    assert "missing  หนึ่งหมื่น is in the source but not in the translation" in output


def test_agreeing_pair_says_so() -> None:
    code, output = _facts("Cover starts on 1 January 2024.", "เริ่มวันที่ ๑ ม.ค. ๖๗")
    assert code == 0, output
    assert "| 0 issues" in output
    assert "facts agree" in output


def test_pair_without_facts_says_so() -> None:
    code, output = _facts("Read your policy.", "โปรดอ่านกรมธรรม์")
    assert code == 0, output
    assert "0 facts in source | 0 issues" in output
    assert "no facts" in output


def test_one_pair_json_is_the_full_result() -> None:
    code, output = _facts("The premium is 12,500 baht.", "เบี้ยประกันภัย 12,600 บาท", "--json")
    assert code == 0, output
    result = json.loads(output)
    assert result["lang_pair"] == "en-GB->th-TH"
    assert result["report"]["ok"] is False
    assert [issue["kind"] for issue in result["report"]["issues"]] == ["missing", "extra"]
    assert result["report"]["source_facts"][0]["values"] == ["n:12500"]


def test_batch_writes_results_and_summary(tmp_path: Path) -> None:
    pairs = tmp_path / "pairs.jsonl"
    rows = [
        {"id": "digit", "source": "The premium is 12,500 baht.", "target": "เบี้ยประกันภัย 12,600 บาท"},
        {
            "id": "same",
            "source": "Cover starts on 1 January 2024.",
            "target": "เริ่มวันที่ 1 มกราคม 2567",
        },
        {"id": "words", "source": "Read your policy.", "target": "โปรดอ่านกรมธรรม์"},
        {
            "id": "dropped",
            "source": "ปรับไม่เกินห้าแสนบาท และปรับอีกวันละหนึ่งหมื่นบาท",
            "reference": "a fine not exceeding Baht 500,000",
            "source_lang": "th",
            "target_lang": "en",
        },
    ]
    pairs.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    out = tmp_path / "out"

    code, output = _facts("--file", str(pairs), "--out", str(out))
    assert code == 0, output

    lines = (out / "results.jsonl").read_text("utf-8").splitlines()
    results = [json.loads(line) for line in lines]
    assert [r["id"] for r in results] == ["digit", "same", "words", "dropped"]
    assert [r["report"]["ok"] for r in results] == [False, True, True, False]
    assert results[3]["lang_pair"] == "th-TH->en-GB"

    summary = (out / "summary.md").read_text("utf-8")
    assert summary == output.split("Wrote ")[0]
    assert "- Pairs checked: 4 (3 have numbers, amounts, IDs or dates in the source)" in summary
    assert "- Pairs to check: 2" in summary
    assert "- Issues: 3 (2 missing, 1 extra, 0 currency, 0 calendar)" in summary
    assert "| en-GB->th-TH | 3 | 1 |" in summary
    assert "| th-TH->en-GB | 1 | 1 |" in summary
    assert (
        "| digit | en-GB->th-TH | 12,500 baht is in the source but not in the translation<br>"
        "12,600 บาท is in the translation but not in the source |"
    ) in summary
    assert "| same |" not in summary
    assert f"Wrote {out}" in output


def test_batch_json_prints_the_summary(tmp_path: Path) -> None:
    pairs = tmp_path / "pairs.csv"
    pairs.write_text(
        "id,source,target,direction\n"
        "a,The premium is 12500 baht.,เบี้ยประกันภัย 12500 บาท,en->th\n"
        'b,ปรับไม่เกินห้าแสนบาท,"a fine of Baht 50,000",th-en\n',
        encoding="utf-8",
    )
    code, output = _facts("--file", str(pairs), "--out", str(tmp_path / "out"), "--json")
    assert code == 0, output
    summary = json.loads(output.split("Wrote ")[0])
    assert summary["pairs"] == 2
    assert summary["pairs_with_issues"] == 1
    assert summary["issues"] == {"missing": 1, "extra": 1, "currency": 0, "calendar": 0}
    assert [d["lang_pair"] for d in summary["directions"]] == ["en-GB->th-TH", "th-TH->en-GB"]


def test_summary_lists_at_most_fifty_pairs(tmp_path: Path) -> None:
    pairs = tmp_path / "pairs.jsonl"
    rows = [
        {"id": f"p{i}", "source": f"Pay {i + 100} baht.", "target": "ชำระ 1 บาท"} for i in range(53)
    ]
    pairs.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    code, output = _facts("--file", str(pairs), "--out", str(tmp_path / "out"))
    assert code == 0, output
    assert "| p49 |" in output
    assert "| p50 |" not in output
    assert "… and 3 more in `results.jsonl`." in output


def test_public_test_set_reads_as_is(tmp_path: Path) -> None:
    head = TEST_SET.read_text("utf-8").splitlines()[:5]
    pairs = tmp_path / "test_set.jsonl"
    pairs.write_text("\n".join(head) + "\n", encoding="utf-8")
    out = tmp_path / "out"
    code, output = _facts("--file", str(pairs), "--out", str(out))
    assert code == 0, output
    results = [json.loads(line) for line in (out / "results.jsonl").read_text("utf-8").splitlines()]
    assert [r["id"] for r in results] == [json.loads(line)["id"] for line in head]
    # Item one ("B.E. 2535 (1992)" against "พ.ศ. ๒๕๓๕") is the PAR-158 regression case.
    assert results[0]["report"]["ok"] is True


def test_default_output_directory_is_under_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings.model_validate({"runs_dir": tmp_path / "runs"})
    monkeypatch.setattr(fact_check_cli, "get_settings", lambda: settings)
    pairs = tmp_path / "pairs.jsonl"
    pairs.write_text(
        json.dumps({"source": "Pay 5 baht.", "target": "ชำระ 5 บาท"}), encoding="utf-8"
    )
    code, output = _facts("--file", str(pairs))
    assert code == 0, output
    [run_dir] = (tmp_path / "runs").iterdir()
    assert run_dir.name.endswith("-facts")
    assert (run_dir / "results.jsonl").exists()
    assert (run_dir / "summary.md").exists()


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["source", "--file", "pairs.jsonl"], "Give either SOURCE TARGET or --file, not both"),
        (["only source"], "Give SOURCE and TARGET, or --file"),
    ],
)
def test_usage_errors(tmp_path: Path, args: list[str], message: str, ci: bool) -> None:
    (tmp_path / "pairs.jsonl").write_text("{}", encoding="utf-8")
    args = [str(tmp_path / a) if a == "pairs.jsonl" else a for a in args]
    code, output = _facts(*args)
    assert code == 2
    assert message in " ".join(output.replace("│", " ").split())
    assert ("\x1b[" in _raw(*args)) is ci  # the CI variant really is coloured


def test_bad_file_names_the_line(tmp_path: Path) -> None:
    pairs = tmp_path / "pairs.jsonl"
    pairs.write_text('{"source": "a", "target": "b"}\n{"source": "a"}\n', encoding="utf-8")
    code, output = _facts("--file", str(pairs), "--out", str(tmp_path / "out"))
    assert code == 1
    assert f"{pairs}:2: empty target" in output
    assert not (tmp_path / "out").exists()


def test_unknown_language_in_a_file_row_is_a_file_error(tmp_path: Path) -> None:
    pairs = tmp_path / "pairs.jsonl"
    pairs.write_text('{"source": "a", "target": "b", "target_lang": "xx"}\n', encoding="utf-8")
    code, output = _facts("--file", str(pairs), "--out", str(tmp_path / "out"))
    assert code == 1
    assert f"{pairs}:1:" in output
    assert "xx" in output


def test_unknown_language_of_one_pair_exits_2() -> None:
    code, output = _facts("--to", "xx", "Pay 5 baht.", "5")
    assert code == 2
    assert "No profile for 'xx'" in output
