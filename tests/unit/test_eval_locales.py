"""`parlance eval --target-locale` (PAR-208): a locale for item targets that set none."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parlance import cli
from parlance.eval import scoring_cli
from parlance.eval.dataset import load_dataset, parse_locales, with_target_locales
from parlance.profiles import UnknownLanguageError
from tests.eval_runs import SMOKE, eval_run, score
from tests.fakes import FakeChatModel


def test_a_locale_is_keyed_by_its_language() -> None:
    assert parse_locales(["en-US", " th-TH "]) == {"en": "en-US", "th": "th-TH"}
    assert parse_locales([]) == {}


@pytest.mark.parametrize("value", ["en", "en_US", "en-", "e-US", "en-US;x"])
def test_a_value_that_is_not_a_locale_is_refused(value: str) -> None:
    with pytest.raises(ValueError, match="not a locale"):
        parse_locales([value])


def test_an_unknown_language_or_two_locales_for_one_are_refused() -> None:
    with pytest.raises(UnknownLanguageError):
        parse_locales(["xx-YY"])
    with pytest.raises(ValueError, match="two locales for en"):
        parse_locales(["en-US", "en-AU"])


def test_the_locale_fills_only_targets_in_its_language_that_set_none() -> None:
    items = load_dataset(SMOKE)
    own = items[-1].model_copy(update={"target_locale": "en-AU"})
    changed = with_target_locales([*items, own], {"en": "en-US"})
    for before, after in zip([*items, own], changed, strict=True):
        assert after.source_locale == before.source_locale  # a source side never changes
        expected = "en-US" if before.target_lang == "en" else None
        assert after.target_locale == (before.target_locale or expected)
    assert changed[-1].target_locale == "en-AU"  # the test set's own locale wins
    assert any(i.target_locale == "en-US" for i in changed)


def test_eval_tells_the_translator_the_locale_and_records_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chat = FakeChatModel()
    run_dir = eval_run(
        tmp_path, monkeypatch, modes="plain", extra=("--target-locale", "en-US"), chat=chat
    )
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["target_locale_overrides"] == {"en": "en-US"}
    users = [user for _, user in chat.prompts]
    assert any("to English (en-US)" in u for u in users)  # th→en
    assert any("from English (en-GB)" in u for u in users)  # en→th: the source is left
    assert not any("to English (en-GB)" in u for u in users)


def test_eval_without_locale_records_none_and_keeps_the_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chat = FakeChatModel()
    run_dir = eval_run(tmp_path, monkeypatch, modes="plain", chat=chat)
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["target_locale_overrides"] == {}
    assert any("to English (en-GB)" in user for _, user in chat.prompts)


def test_a_bad_locale_stops_eval_before_any_model_call(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        cli.app, ["eval", "--set", str(SMOKE), "--modes", "plain", "--target-locale", "english"]
    )
    assert result.exit_code == 2
    assert "not a locale" in result.output


def test_eval_score_uses_the_locale_the_run_was_translated_with(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch, modes="plain", extra=("--target-locale", "en-US"))
    manifest = scoring_cli.read_manifest(run_dir)
    items = scoring_cli.run_items(manifest, None)
    into_english = [i for i in items.values() if i.target_lang == "en"]
    assert into_english
    assert all(i.target_locale == "en-US" for i in into_english)
    assert all(i.source_locale is None for i in items.values())
    record = score(run_dir, monkeypatch)
    assert record["target_locale_overrides"] == {"en": "en-US"}
