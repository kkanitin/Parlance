"""The new-domain playbook works (PAR-119): every command in it runs on the toy `logistics`
domain offline, with a fake model, and writes what the playbook says it writes."""

import csv
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parlance import cli
from parlance.config import PROJECT_ROOT, Settings
from parlance.eval import cli as eval_cli
from tests.fakes import FakeChatModel
from tests.playbook import (
    RUN_PLACEHOLDER,
    TOY_DIRECTORY,
    TOY_DOMAIN,
    needs_postgres,
    playbook_commands,
)

COMMANDS = playbook_commands()


def test_playbook_covers_every_step() -> None:
    names = [
        " ".join(arguments[:2]) if arguments[0] in ("glossary", "memory") else arguments[0]
        for arguments in COMMANDS
    ]
    assert {
        "qa",
        "glossary extract",
        "glossary import",
        "memory import",
        "translate",
        "eval",
        "eval-flagging",
    } <= set(names)
    evals = [arguments for arguments in COMMANDS if arguments[0] == "eval"]
    assert any("plain,glossary,full" in arguments for arguments in evals)
    assert any("--ablation" in arguments for arguments in evals)
    assert any(arguments[0] == "translate" and "--dry-run" in arguments for arguments in COMMANDS)


def test_toy_test_set_is_held_out_from_the_toy_memory() -> None:
    memory_sources = {
        line.split(",")[5]
        for line in (TOY_DIRECTORY / "translation_memory.csv").read_text("utf-8").splitlines()[1:]
    }
    items = [
        json.loads(line)
        for line in (TOY_DIRECTORY / "test_set.jsonl").read_text("utf-8").splitlines()
    ]
    assert items
    for item in items:
        assert item["source"] not in memory_sources
        assert item["domain"] == TOY_DOMAIN
        assert item["origin"] == "synthetic"
        assert item["review_status"] == "pending"


def test_every_offline_command_in_the_playbook_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs_directory = tmp_path / "runs"
    settings = Settings.model_validate({"embedder": "hashing", "runs_dir": runs_directory})
    monkeypatch.setattr(cli, "get_settings", lambda: settings)  # translate
    monkeypatch.setattr(eval_cli, "get_settings", lambda: settings)  # eval
    monkeypatch.setattr("parlance.pipeline.factory.LiteLLMChatModel", lambda **_: FakeChatModel())
    monkeypatch.chdir(PROJECT_ROOT)  # the playbook's paths are relative to the repository

    offline = [arguments for arguments in COMMANDS if not needs_postgres(arguments)]
    assert offline
    eval_runs: list[Path] = []
    for command in offline:
        arguments = [str(eval_runs[-1]) if a == RUN_PLACEHOLDER else a for a in command]
        if arguments[:2] == ["glossary", "extract"]:  # write the candidates under tmp_path
            candidates = tmp_path / "candidates.csv"
            arguments[arguments.index("--out") + 1] = str(candidates)
        before = set(runs_directory.iterdir()) if runs_directory.exists() else set()

        result = CliRunner().invoke(cli.app, arguments)

        assert result.exit_code == 0, (arguments, result.output)
        if arguments[0] == "eval":
            [run] = set(runs_directory.iterdir()) - before
            for name in ("summary.md", "comparisons.json", "results.jsonl", "manifest.json"):
                assert (run / name).is_file(), name
            if "--ablation" in arguments:
                assert "Feature contribution" in (run / "summary.md").read_text("utf-8")
            eval_runs.append(run)
        if arguments[:2] == ["glossary", "extract"]:
            with candidates.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            # The rows the playbook describes: one new term, two swapped conflicts.
            assert [
                (r["term_id"], r["source_term"], r["target_term"], r["existing_target"])
                for r in rows
            ] == [
                ("log-009", "goods", "สินค้า", ""),
                ("log-003", "bill of lading", "ผู้รับตราส่ง", "ใบตราส่ง"),
                ("log-001", "consignee", "ใบตราส่ง", "ผู้รับตราส่ง"),
            ]
            assert all(r["decision"] == "" for r in rows)
            assert "2 skipped as already in the glossary, 2 conflicts" in result.output
        if arguments[0] == "eval-flagging":
            assert (eval_runs[-1] / "flagging.md").is_file()
