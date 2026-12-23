"""Pairwise naturalness judge (PAR-218): language-neutral prompt, shuffled order, counts."""

import json
import re
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parlance import cli
from parlance.config import PROJECT_ROOT, Settings
from parlance.eval import experiments_cli, naturalness_cli
from parlance.eval.experiments import InMemoryExperimentRepository
from parlance.eval.naturalness import (
    DEFAULT_REPEATS,
    FOLDER_NAME,
    JUDGE_FAILED,
    NOT_TRANSLATED,
    Direction,
    ItemNaturalness,
    NaturalnessJudge,
    NaturalnessReport,
    NaturalnessSummary,
    PairedItem,
    SideSpec,
    b_shown_first,
    check_writable,
    flattened,
    judge_item,
    judge_items,
    load_reports,
    needs_judging,
    newest_per_direction,
    parse_answer,
    report_name,
    summarize,
    write_rows,
)
from parlance.eval.runner import ItemResult, RateLimitBackoff
from parlance.models import Usage
from parlance.profiles.registry import available_languages, get_profile
from parlance.prompt_template import PromptTemplate
from parlance.translators.base import ChatCompletion
from tests.eval_runs import SMOKE, eval_run, score
from tests.fakes import ScriptedChatModel

PROMPTS = PROJECT_ROOT / "src" / "parlance" / "prompts"
TEMPLATES = sorted(PROMPTS.glob("naturalness.v*.md"))
DIRECTION = Direction("en", "th", "en-US", "th-TH", "song lyrics")
_TEXT = re.compile(r"Text (\d):\n<<<\n(.*?)\n>>>", re.DOTALL)


def _answer(more_native: str, meaning_changed: str = "none") -> str:
    return json.dumps(
        {"more_native": more_native, "meaning_changed": meaning_changed, "reason": "ok"}
    )


def _prefers(native: set[str]) -> Callable[[str], str]:
    """A judge that always picks the text in ``native`` (tie if neither or both is)."""

    def reply(user: str) -> str:
        shown = dict(_TEXT.findall(user))
        winners = [n for n, text in shown.items() if text in native]
        return _answer(winners[0] if len(winners) == 1 else "tie")

    return reply


def _judge(reply: str | Callable[[str], str]) -> tuple[NaturalnessJudge, ScriptedChatModel]:
    chat = ScriptedChatModel(reply)
    return NaturalnessJudge(chat, PROMPTS), chat


def _item(item_id: str = "i1", a: str | None = "draft", b: str | None = "native") -> PairedItem:
    return PairedItem(item_id, "en->th", "source text", a, b, DIRECTION)


# --- The prompt names no language -------------------------------------------------------


@pytest.mark.parametrize("path", TEMPLATES, ids=lambda path: path.stem)
def test_the_prompt_names_no_language_and_uses_only_latin_script(path: Path) -> None:
    raw = path.read_text(encoding="utf-8")
    names = {get_profile(code).name for code in available_languages()}
    assert names >= {"Thai", "English", "Japanese", "Vietnamese"}
    for name in names:
        assert not re.search(rf"\b{name}\b", raw, re.IGNORECASE), name
    # Letters only from the Latin alphabet: no other script carries a language's examples.
    assert all(ord(ch) < 0x250 for ch in raw if ch.isalpha()), "a non-Latin letter"
    template = PromptTemplate(path)
    assert set(template.sections) >= {"system", "user"}
    for placeholder in ("$target_name", "$genre", "$source_name"):
        assert placeholder in template.sections["system"]


def test_the_target_language_and_genre_come_in_through_placeholders() -> None:
    judge, chat = _judge(_answer("1"))
    judge.judge("source", "one", "two", DIRECTION)
    [(system, user)] = chat.prompts
    flat = " ".join(system.split())
    assert "written natively in Thai for this genre: song lyrics" in flat
    assert "same English source" in flat
    assert "Text 1:\n<<<\none\n>>>" in user
    assert "Text 2:\n<<<\ntwo\n>>>" in user


# --- Parsing ----------------------------------------------------------------------------


def test_an_answer_is_read_from_its_json_even_with_text_around_it() -> None:
    answer = parse_answer('Sure.\n{"more_native": "2", "meaning_changed": "both"}\n')
    assert answer is not None
    assert (answer.more_native, answer.meaning_changed) == ("2", "both")


@pytest.mark.parametrize(
    "text",
    ["no json here", '{"more_native": "3", "meaning_changed": "none"}', "{not json}", ""],
)
def test_an_answer_not_in_the_asked_form_is_none(text: str) -> None:
    assert parse_answer(text) is None


# --- Order and counting -----------------------------------------------------------------


def test_the_order_is_a_seeded_fair_coin() -> None:
    draws = [b_shown_first(7, f"item-{n}", 0) for n in range(400)]
    assert draws == [b_shown_first(7, f"item-{n}", 0) for n in range(400)]
    assert 0.4 < sum(draws) / len(draws) < 0.6
    assert draws != [b_shown_first(8, f"item-{n}", 0) for n in range(400)]


def test_a_judge_that_sees_the_native_text_picks_it_whatever_the_order() -> None:
    judge, chat = _judge(_prefers({"native"}))
    row = judge_item(judge, _item(), repeats=6, seed=3)
    assert (row.judged, row.b_wins, row.a_wins, row.ties) == (6, 6, 0, 0)
    assert row.score == 1.0
    shown_first = [user.index("native") < user.index("draft") for _, user in chat.prompts]
    assert True in shown_first  # both orders were used
    assert False in shown_first
    assert row.first_preferred == sum(shown_first)
    assert row.cost_usd == pytest.approx(6 * 0.003)


def test_a_judge_that_always_picks_the_first_text_shows_as_position_bias() -> None:
    judge, _ = _judge(_answer("1"))
    rows = judge_items(judge, [_item(f"i{n}") for n in range(40)], repeats=3, seed=1)
    [summary] = summarize(rows)
    assert summary.first_preferred_share == 100.0
    assert summary.b_win_rate is not None
    assert 30 < summary.b_win_rate < 70  # the shuffle cancels it out
    assert summary.verdict == "none"


def test_meaning_changes_are_mapped_back_to_the_side_that_was_shown() -> None:
    judge, chat = _judge(_answer("tie", "1"))
    row = judge_item(judge, _item(), repeats=4, seed=5)
    b_first = [user.index("native") < user.index("draft") for _, user in chat.prompts]
    assert row.ties == 4
    assert row.meaning_changed_b == sum(b_first)
    assert row.meaning_changed_a == 4 - sum(b_first)
    both = judge_item(_judge(_answer("2", "both"))[0], _item(), repeats=2, seed=5)
    assert (both.meaning_changed_a, both.meaning_changed_b) == (2, 2)


def test_identical_texts_are_a_tie_with_no_call() -> None:
    judge, chat = _judge(_answer("1"))
    row = judge_item(judge, _item(a="same text ", b=" same text"), repeats=3, seed=1)
    assert (row.judged, row.ties, row.score) == (3, 3, 0.5)
    assert chat.prompts == []


def test_an_untranslated_item_is_not_judged() -> None:
    judge, chat = _judge(_answer("1"))
    row = judge_item(judge, _item(b=None), repeats=3, seed=1)
    assert row.score is None
    assert row.reason == NOT_TRANSLATED
    assert chat.prompts == []


@pytest.mark.parametrize("blank", ["", "  \n "])
def test_blank_text_is_not_judged_and_not_counted_as_a_paid_call(blank: str) -> None:
    judge, chat = _judge(_answer("1"))
    for item in (_item(a=blank), _item(b=blank)):
        assert not needs_judging(item)
        row = judge_item(judge, item, repeats=3, seed=1)
        assert (row.score, row.reason) == (None, NOT_TRANSLATED)
    assert chat.prompts == []
    assert needs_judging(_item())
    assert not needs_judging(_item(a="same", b=" same "))


class _Failing:
    name = "fake/failing"

    def __init__(self, error: Exception, fail_times: int) -> None:
        self._error, self._left = error, fail_times
        self.calls = 0

    def complete(self, system: str, user: str) -> ChatCompletion:
        self.calls += 1
        if self._left:
            self._left -= 1
            raise self._error
        return ChatCompletion(text=_answer("tie"), model=self.name, usage=Usage(cost_usd=0.01))


class RateLimitError(Exception):
    """HTTP 429, as LiteLLM's, which `is_rate_limit` recognises."""

    status_code = 429


def test_a_rate_limited_call_is_retried_and_another_error_counts_as_a_failed_repeat() -> None:
    limited = _Failing(RateLimitError("slow down"), fail_times=2)
    judge = NaturalnessJudge(limited, PROMPTS)
    row = judge_item(judge, _item(), repeats=1, seed=1, sleep=lambda _: None)
    assert (row.judged, row.failed_repeats, limited.calls) == (1, 0, 3)

    broken = NaturalnessJudge(_Failing(RuntimeError("the text is quoted here"), 9), PROMPTS)
    row = judge_item(broken, _item(), repeats=2, seed=1, backoff=RateLimitBackoff(max_retries=0))
    assert (row.judged, row.failed_repeats, row.score) == (0, 2, None)
    assert row.reason == f"{JUDGE_FAILED}: RuntimeError"  # no message: it can quote the text


def test_an_unusable_answer_is_counted_and_not_judged() -> None:
    judge, _ = _judge("I cannot decide.")
    row = judge_item(judge, _item(), repeats=2, seed=1)
    assert (row.judged, row.unparsed, row.score) == (0, 2, None)


def test_the_summary_is_per_direction_with_an_interval() -> None:
    rows = [
        ItemNaturalness(item_id=f"e{n}", pair="en->th", repeats=3, judged=3, b_wins=3)
        for n in range(20)
    ] + [
        ItemNaturalness(item_id=f"t{n}", pair="th->en", repeats=3, judged=3, a_wins=2, ties=1)
        for n in range(20)
    ]
    by_pair = {s.pair: s for s in summarize(rows)}
    en_th, th_en = by_pair["en->th"], by_pair["th->en"]
    assert en_th.b_win_rate == 100.0
    assert en_th.verdict == "b"
    assert en_th.ci_low is not None
    assert en_th.ci_low > 50
    assert en_th.p_value is not None
    assert en_th.p_value < 0.05
    assert th_en.b_win_rate == pytest.approx(100 / 6)
    assert th_en.verdict == "a"
    assert th_en.tie_share == pytest.approx(100 / 3)


@pytest.mark.parametrize("items", [1, 3, 5])
def test_a_few_items_that_agree_get_no_verdict(items: int) -> None:
    # Their bootstrap interval is the single point 100, but the test cannot pass yet.
    rows = [
        ItemNaturalness(item_id=f"e{n}", pair="en->th", repeats=3, judged=3, b_wins=3)
        for n in range(items)
    ]
    [summary] = summarize(rows)
    assert (summary.ci_low, summary.ci_high) == (100.0, 100.0)
    assert summary.p_value is not None
    assert summary.p_value >= 0.05
    assert summary.verdict == "none"


def test_flattening_puts_each_text_on_one_line_and_names_the_report_apart() -> None:
    item = flattened(_item(a="line one\n  line two", b="native\nverse"))
    assert (item.a, item.b, item.source) == ("line one line two", "native verse", "source text")
    judge, chat = _judge(_answer("tie"))
    judge_item(judge, item, repeats=1, seed=1)
    [(_, user)] = chat.prompts
    assert "line one line two" in user
    assert report_name("full", SideSpec(), "flattened") == "full__vs__reference__flattened"
    # Texts that differ only in layout are identical once flattened: a tie with no call.
    same = flattened(_item(a="a b\nc", b="a\nb c"))
    assert judge_item(judge, same, repeats=2, seed=1).ties == 2


def test_report_names_are_paths() -> None:
    a = SideSpec(run_id="20261219T000000Z", variant="llm[domain+glossary]@ollama_chat/x:7b")
    assert report_name("full", SideSpec()) == "full__vs__reference"
    assert "/" not in report_name("llm[a+b]", a)
    assert "[" not in report_name("llm[a+b]", a)


def test_another_prompt_version_is_named_apart_and_the_default_is_not() -> None:
    assert report_name("full", SideSpec(), version="v1") == "full__vs__reference"
    name = report_name("full", SideSpec(), "flattened", "en->th", "v2")
    assert name == "full__vs__reference__flattened__en-th__v2"


FEATURES = "domain+glossary+register+context+memory+naturalize+language_pack"
LONG = f"llm[{FEATURES}+stable_prefix]@anthropic/claude-sonnet-5-5"
LONGER = f"llm[{FEATURES}+locale_formatting+stable_prefix]@anthropic/claude-sonnet-5-5"


def test_long_variants_get_a_file_name_the_system_takes_and_stay_apart() -> None:
    a = SideSpec(run_id="20261221T030225Z", variant=LONG)
    names = {report_name(LONGER, a, pair=pair) for pair in (None, "en->th", "th->en")}
    names.add(report_name(LONGER, a, version="v2"))
    names.add(report_name(LONGER, a, "flattened"))
    assert len(names) == 5
    assert all(len(f"{name}.jsonl") <= 255 for name in names)
    assert report_name(LONGER, a) == report_name(LONGER, a)
    # Only a name that would not fit is cut, so recorded reports keep theirs.
    model = "anthropic-claude-sonnet-5-5"
    side = f"llm-{FEATURES}+stable_prefix-{model}".replace("_", "-")
    assert report_name(LONG, SideSpec(run_id="20261221T030225Z", variant=LONG)) == (
        f"{side}__vs__20261221T030225Z-{side}"
    )


def test_a_path_that_cannot_be_written_is_refused_before_any_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch, modes="plain")
    chat = ScriptedChatModel(_answer("1"))
    _patch_judge(monkeypatch, chat)
    (run_dir / FOLDER_NAME / "plain__vs__reference.jsonl").mkdir(parents=True)  # not a file
    command = ["eval-naturalness", str(run_dir), "--against-reference", "--genre", "g"]
    result = CliRunner().invoke(cli.app, command)
    assert result.exit_code == 2
    assert "cannot write the judgements" in result.output
    assert chat.prompts == []


def test_checking_the_path_leaves_no_file_and_changes_none(tmp_path: Path) -> None:
    check_writable(tmp_path, "full", SideSpec(), "kept")
    assert list((tmp_path / FOLDER_NAME).iterdir()) == []
    path = write_rows(tmp_path, "full", SideSpec(), "kept", [])
    path.write_text("paid\n", encoding="utf-8")
    check_writable(tmp_path, "full", SideSpec(), "kept")
    assert path.read_text(encoding="utf-8") == "paid\n"


def test_judging_with_v2_keeps_the_v1_report_and_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch, modes="plain")
    chat = ScriptedChatModel(_prefers({r.reference for r in _results(run_dir)}))
    _patch_judge(monkeypatch, chat)
    command = ["eval-naturalness", str(run_dir), "--against-reference", "--genre", "g"]
    first = CliRunner().invoke(cli.app, command)
    assert first.exit_code == 0, first.output
    before = {p: p.read_bytes() for p in (run_dir / FOLDER_NAME).glob("*.json*")}
    second = CliRunner().invoke(cli.app, [*command, "--template-version", "v2"])
    assert second.exit_code == 0, second.output
    assert before
    assert all(p.read_bytes() == content for p, content in before.items())
    assert (run_dir / FOLDER_NAME / "plain__vs__reference__v2.jsonl").is_file()
    versions = {r.judge_template.partition("@")[0] for r in load_reports(run_dir)}
    assert versions == {"naturalness.v1", "naturalness.v2"}


# --- The command ------------------------------------------------------------------------


def _patch_judge(monkeypatch: pytest.MonkeyPatch, chat: ScriptedChatModel) -> None:
    settings = Settings.model_validate({"embedder": "hashing"})
    monkeypatch.setattr(naturalness_cli, "get_settings", lambda: settings)
    monkeypatch.setattr(naturalness_cli, "build_chat_model", lambda *_: chat)


def _results(run_dir: Path) -> list[ItemResult]:
    lines = (run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()
    return [ItemResult.model_validate_json(line) for line in lines]


def test_the_command_judges_a_run_against_the_reference_and_writes_no_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch, modes="plain")
    results = _results(run_dir)
    chat = ScriptedChatModel(_prefers({r.reference for r in results}))
    _patch_judge(monkeypatch, chat)
    out = CliRunner().invoke(
        cli.app,
        ["eval-naturalness", str(run_dir), "--against-reference", "--genre", "song lyrics"],
    )
    assert out.exit_code == 0, out.output
    assert "A reads more native" in out.output or "no difference shown" in out.output
    [report] = load_reports(run_dir)
    assert report.a == SideSpec()
    assert report.b.variant == "plain"
    assert report.genre == "song lyrics"
    assert report.judge_template.startswith("naturalness.v1@")
    for summary in report.summaries:
        assert summary.b_win_rate == 0.0  # the reference always won
    # The Thai pack's pattern rate (PAR-219) is printed and written next to the report.
    assert "Translationese pattern rate" in out.output
    [rates] = (run_dir / FOLDER_NAME / "patterns").iterdir()
    assert rates.name == "plain__vs__reference.json"
    written = "".join(
        p.read_text(encoding="utf-8") for p in (run_dir / FOLDER_NAME).rglob("*") if p.is_file()
    )
    for row in results:
        for text in (row.source, row.reference, row.hypothesis or ""):
            assert text not in written


def test_the_command_needs_exactly_one_side_to_compare_with(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch, modes="plain")
    _patch_judge(monkeypatch, ScriptedChatModel(_answer("1")))
    neither = CliRunner().invoke(cli.app, ["eval-naturalness", str(run_dir), "--genre", "x"])
    both = CliRunner().invoke(
        cli.app,
        [
            *("eval-naturalness", str(run_dir), "--genre", "x", "--against-reference"),
            *("--against", str(run_dir)),
        ],
    )
    assert neither.exit_code == both.exit_code == 2
    same = CliRunner().invoke(
        cli.app, ["eval-naturalness", str(run_dir), "--genre", "x", "--against", str(run_dir)]
    )
    assert same.exit_code == 2
    assert "same run" in same.output


def test_two_runs_are_judged_then_recorded_and_shown_in_eval_compare(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = eval_run(tmp_path, monkeypatch, modes="plain")
    second = eval_run(tmp_path, monkeypatch, modes="glossary", reply=lambda s: s.lower())
    chat = ScriptedChatModel(_prefers({r.hypothesis or "" for r in _results(second)}))
    _patch_judge(monkeypatch, chat)
    out = CliRunner().invoke(
        cli.app,
        [
            *("eval-naturalness", str(second), "--against", str(first)),
            *("--genre", "test text", "--repeats", "2", "--quiet"),
        ],
    )
    assert out.exit_code == 0, out.output
    [report] = load_reports(second)
    assert report.a.run_id == first.name
    assert report.a.variant == "plain"

    for run_dir in (first, second):
        score(run_dir, monkeypatch)
    compared = CliRunner().invoke(cli.app, ["eval-compare", str(first), str(second)])
    assert compared.exit_code == 0, compared.output
    assert f"## Naturalness: {second.name}:glossary (B) vs {first.name}:plain (A)" in (
        compared.output
    )

    repository = InMemoryExperimentRepository()
    monkeypatch.setattr(experiments_cli, "build_repository", lambda: repository)
    for run_dir in (first, second):
        result = CliRunner().invoke(cli.app, ["experiments", "record", str(run_dir)])
        assert result.exit_code == 0, result.output
    [recorded] = repository.find(second.name)
    assert {n.pair for n in recorded.naturalness} == {"en->th", "th->en"}
    assert all(n.against == f"{first.name}:plain" for n in recorded.naturalness)
    critic = Settings.model_validate({"embedder": "hashing"}).critic_model
    assert all(n.judge_model == critic for n in recorded.naturalness)
    shown = CliRunner().invoke(cli.app, ["experiments", "show", first.name, second.name])
    assert shown.exit_code == 0, shown.output
    assert "**Naturalness**" in shown.output
    assert f"| {second.name}:glossary | en->th | {first.name}:plain | test text |" in (shown.output)


def test_one_pair_is_judged_alone_and_named_apart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = eval_run(tmp_path, monkeypatch, modes="plain")
    second = eval_run(tmp_path, monkeypatch, modes="glossary", reply=lambda s: s.lower())
    chat = ScriptedChatModel(_answer("1"))
    _patch_judge(monkeypatch, chat)
    in_pair = [r for r in _results(second) if r.pair == "en->th"]
    for against in (("--against-reference",), ("--against", str(first))):
        chat.prompts.clear()
        out = CliRunner().invoke(
            cli.app,
            [*("eval-naturalness", str(second), "--genre", "x", "--pair", "en->th"), *against],
        )
        assert out.exit_code == 0, out.output
        assert len(chat.prompts) == len(in_pair) * DEFAULT_REPEATS
    reports = load_reports(second)
    assert {r.pair for r in reports} == {"en->th"}
    assert all({s.pair for s in r.summaries} == {"en->th"} for r in reports)
    names = sorted(p.name for p in (second / FOLDER_NAME).glob("*.json"))
    assert names == [
        f"glossary__vs__{first.name}-plain__en-th.json",
        "glossary__vs__reference__en-th.json",
    ]


def test_a_pair_the_run_does_not_have_is_refused_before_any_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch, modes="plain")
    chat = ScriptedChatModel(_answer("1"))
    _patch_judge(monkeypatch, chat)
    out = CliRunner().invoke(
        cli.app,
        [
            *("eval-naturalness", str(run_dir), "--against-reference", "--genre", "x"),
            "--pair",
            "en-th",
        ],
    )
    assert out.exit_code == 2
    assert "no pair 'en-th'" in out.output
    assert chat.prompts == []


def test_runs_on_other_test_sets_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = eval_run(tmp_path, monkeypatch, modes="plain")
    second = eval_run(tmp_path, monkeypatch, modes="plain")
    manifest = json.loads((first / "manifest.json").read_text(encoding="utf-8"))
    manifest["dataset_sha256"] = "0" * 64
    (first / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    _patch_judge(monkeypatch, ScriptedChatModel(_answer("1")))
    out = CliRunner().invoke(
        cli.app, ["eval-naturalness", str(second), "--against", str(first), "--genre", "x"]
    )
    assert out.exit_code == 2
    assert "different test sets" in out.output


def test_a_run_without_references_is_refused_against_the_reference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # As a forward round-trip set: every reference is empty by design.
    blank_set = tmp_path / "no_references.jsonl"
    rows = [json.loads(line) for line in SMOKE.read_text(encoding="utf-8").splitlines()]
    blank_set.write_text(
        "".join(
            json.dumps({**row, "reference": "", "expected_terms": []}, ensure_ascii=False) + "\n"
            for row in rows
        ),
        encoding="utf-8",
    )
    run_dir = eval_run(
        tmp_path / "runs", monkeypatch, modes="plain", extra=("--set", str(blank_set))
    )
    chat = ScriptedChatModel(_answer("1"))
    _patch_judge(monkeypatch, chat)
    out = CliRunner().invoke(
        cli.app, ["eval-naturalness", str(run_dir), "--against-reference", "--genre", "x"]
    )
    assert out.exit_code == 2
    assert "no references" in out.output
    assert chat.prompts == []


@pytest.mark.parametrize("seed", ["-5", str(2**63)])
def test_a_seed_numpy_or_the_record_cannot_hold_is_refused_before_any_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, seed: str
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch, modes="plain")
    chat = ScriptedChatModel(_answer("1"))
    _patch_judge(monkeypatch, chat)
    out = CliRunner().invoke(
        cli.app,
        ["eval-naturalness", str(run_dir), "--against-reference", "--genre", "x", "--seed", seed],
    )
    assert out.exit_code == 2
    assert chat.prompts == []


def test_the_judged_rows_are_kept_if_the_summary_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch, modes="plain")
    _patch_judge(monkeypatch, ScriptedChatModel(_answer("1")))

    def broken(*_: object, **__: object) -> None:
        raise RuntimeError("summary failed")

    monkeypatch.setattr(naturalness_cli, "summarize", broken)
    out = CliRunner().invoke(
        cli.app, ["eval-naturalness", str(run_dir), "--against-reference", "--genre", "x"]
    )
    assert out.exit_code != 0
    rows = (run_dir / FOLDER_NAME / "plain__vs__reference.jsonl").read_text(encoding="utf-8")
    assert len(rows.splitlines()) == len(_results(run_dir))
    assert not (run_dir / FOLDER_NAME / "plain__vs__reference.json").exists()


def test_eval_compare_shows_each_layout_judged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = eval_run(tmp_path, monkeypatch, modes="plain")
    second = eval_run(tmp_path, monkeypatch, modes="glossary", reply=lambda s: s.lower())
    _patch_judge(monkeypatch, ScriptedChatModel(_answer("1")))
    for run_dir in (first, second):
        score(run_dir, monkeypatch)
    judge = [*("eval-naturalness", str(second), "--against", str(first), "--genre", "x")]
    heading = f"## Naturalness: {second.name}:glossary (B) vs {first.name}:plain (A)"

    flat = CliRunner().invoke(cli.app, [*judge, "--flatten-lines", "--quiet"])
    assert flat.exit_code == 0, flat.output
    out = tmp_path / "compare.json"
    compared = CliRunner().invoke(
        cli.app, ["eval-compare", str(first), str(second), "--out", str(out)]
    )
    assert compared.exit_code == 0, compared.output
    assert f"{heading}, lines flattened" in compared.output
    assert compared.output.count("## Naturalness:") == 1
    assert [r["layout"] for r in json.loads(out.read_text(encoding="utf-8"))["naturalness"]] == [
        "flattened"
    ]

    kept = CliRunner().invoke(cli.app, [*judge, "--quiet"])
    assert kept.exit_code == 0, kept.output
    compared = CliRunner().invoke(
        cli.app, ["eval-compare", str(first), str(second), "--out", str(out)]
    )
    assert compared.output.count("## Naturalness:") == 2
    assert [r["layout"] for r in json.loads(out.read_text(encoding="utf-8"))["naturalness"]] == [
        "kept",
        "flattened",
    ]


def test_a_pair_report_is_shown_in_eval_compare_and_replaces_that_direction_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = eval_run(tmp_path, monkeypatch, modes="plain")
    second = eval_run(tmp_path, monkeypatch, modes="glossary", reply=lambda s: s.lower())
    _patch_judge(monkeypatch, ScriptedChatModel(_answer("1")))
    clock: Iterator[datetime] = (
        datetime(2026, 12, 21, tzinfo=UTC) + timedelta(minutes=n) for n in range(100)
    )
    monkeypatch.setattr(naturalness_cli, "now", lambda: next(clock))  # each report is newer
    for run_dir in (first, second):
        score(run_dir, monkeypatch)
    judge = [*("eval-naturalness", str(second), "--against", str(first), "--genre", "x")]
    out = tmp_path / "compare.json"

    def compared_pairs() -> list[list[str]]:
        result = CliRunner().invoke(
            cli.app, ["eval-compare", str(first), str(second), "--out", str(out)]
        )
        assert result.exit_code == 0, result.output
        reports = json.loads(out.read_text(encoding="utf-8"))["naturalness"]
        return [[s["pair"] for s in r["summaries"]] for r in reports]

    # A report on one direction only (`--pair`, named apart) is still found.
    one = CliRunner().invoke(cli.app, [*judge, "--pair", "en->th", "--quiet"])
    assert one.exit_code == 0, one.output
    assert compared_pairs() == [["en->th"]]

    # Both directions judged later: the newer en->th replaces the older; no direction twice.
    both = CliRunner().invoke(cli.app, [*judge, "--repeats", "2", "--quiet"])
    assert both.exit_code == 0, both.output
    shown = compared_pairs()
    assert sorted(pair for pairs in shown for pair in pairs) == ["en->th", "th->en"]

    repository = InMemoryExperimentRepository()
    monkeypatch.setattr(experiments_cli, "build_repository", lambda: repository)
    recorded_run = CliRunner().invoke(cli.app, ["experiments", "record", str(second)])
    assert recorded_run.exit_code == 0, recorded_run.output
    [recorded] = repository.find(second.name)
    assert sorted((n.pair, n.repeats) for n in recorded.naturalness) == [
        ("en->th", 2),
        ("th->en", 2),
    ]


def test_only_the_newest_measurement_of_a_direction_is_kept() -> None:
    def report(pair_list: list[str], minute: int, judge_model: str = "judge") -> NaturalnessReport:
        return NaturalnessReport(
            a=SideSpec(),
            b=SideSpec(run_id="r", variant="v"),
            dataset_sha256="x",
            genre="g",
            judge_model=judge_model,
            judge_template="t",
            repeats=1,
            seed=1,
            significance={},
            created_at=datetime(2026, 12, 21, 0, minute, tzinfo=UTC),
            summaries=[NaturalnessSummary(pair=p, items=1, judged=1) for p in pair_list],
        )

    full, later_pair = report(["en->th", "th->en"], 0), report(["en->th"], 5)
    other_judge = report(["en->th"], 1, judge_model="another")
    kept = newest_per_direction([full, later_pair, other_judge])
    assert [[s.pair for s in r.summaries] for r in kept] == [["th->en"], ["en->th"], ["en->th"]]
    # An older pair report gives way to a newer full one and disappears.
    kept = newest_per_direction([report(["en->th"], 0), report(["en->th", "th->en"], 5)])
    assert [[s.pair for s in r.summaries] for r in kept] == [["en->th", "th->en"]]
