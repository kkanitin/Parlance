"""Stored eval runs for the tuning commands' tests (PAR-201, PAR-202, PAR-211): offline."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parlance import cli
from parlance.config import PROJECT_ROOT, Settings
from parlance.eval import cli as eval_cli
from parlance.eval import scoring_cli
from parlance.scoring.scorer import Scorer
from tests.fakes import FakeChatModel
from tests.scoring_fakes import build_scorer

SMOKE = PROJECT_ROOT / "tests" / "fixtures" / "smoke.jsonl"
GLOSSARY_CSV = PROJECT_ROOT / "data" / "glossary.csv"


def eval_run(
    out: Path,
    monkeypatch: pytest.MonkeyPatch,
    modes: str = "plain,glossary",
    reply: Callable[[str], str] | None = None,
    *,
    extra: tuple[str, ...] = (),
    chat: FakeChatModel | None = None,
) -> Path:
    """A real `parlance eval` run on the synthetic smoke set with a fake model.

    ``extra`` adds eval options; ``chat`` is the fake model, to read its prompts after.
    """
    settings = Settings.model_validate({"embedder": "hashing"})
    monkeypatch.setattr(eval_cli, "get_settings", lambda: settings)
    chat = chat or (FakeChatModel(reply=reply) if reply else FakeChatModel())
    monkeypatch.setattr("parlance.pipeline.factory.LiteLLMChatModel", lambda **_: chat)
    out.mkdir(parents=True, exist_ok=True)
    before = set(out.iterdir())
    args = ["eval", "--set", str(SMOKE), "--modes", modes, "--quiet"]
    args += ["--glossary-csv", str(GLOSSARY_CSV), "--out", str(out)]
    args += list(extra)
    result = CliRunner().invoke(cli.app, args)
    assert result.exit_code == 0, result.output
    [run_dir] = set(out.iterdir()) - before
    return run_dir


def score(
    run_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    scorer: Callable[[], Scorer] = build_scorer,
    extra: tuple[str, ...] = (),
) -> dict[str, object]:
    """`parlance eval-score` on ``run_dir`` with a scorer on fakes; its scorecard.json."""
    monkeypatch.setattr(scoring_cli, "build_scorer", lambda *_, **__: scorer())
    monkeypatch.setattr(
        scoring_cli, "get_settings", lambda: Settings.model_validate({"embedder": "hashing"})
    )
    result = CliRunner().invoke(cli.app, ["eval-score", str(run_dir), "--quiet", *extra])
    assert result.exit_code == 0, result.output
    loaded: dict[str, object] = json.loads((run_dir / "scorecard.json").read_text(encoding="utf-8"))
    return loaded
