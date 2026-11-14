"""Run directories are never shared (two evals started in the same second, PAR-74)."""

from pathlib import Path

from parlance.cli_common import new_run_dir


def test_runs_started_in_the_same_second_get_their_own_directory(tmp_path: Path) -> None:
    first = new_run_dir(tmp_path / "runs", "20261110T054237Z")
    (first / "results.jsonl").write_text("first\n", encoding="utf-8")
    second = new_run_dir(tmp_path / "runs", "20261110T054237Z")
    third = new_run_dir(tmp_path / "runs", "20261110T054237Z")

    assert [first.name, second.name, third.name] == [
        "20261110T054237Z",
        "20261110T054237Z-2",
        "20261110T054237Z-3",
    ]
    assert second.is_dir()
    assert not any(second.iterdir())
    assert (first / "results.jsonl").read_text(encoding="utf-8") == "first\n"
