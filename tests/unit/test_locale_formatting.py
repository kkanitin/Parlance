"""Locale formatting by rule (PAR-236): a genre entry's digits and list-item ending, applied to
the model's answers before the checks. Off unless the request asks and the entry has some."""

import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from parlance import cli
from parlance.eval.dataset import load_dataset
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import Mode, TranslationRequest, TranslationResult
from parlance.naturalize.guard import worse_gates
from parlance.naturalize.rewriter import Rewriter
from parlance.pipeline import locale_formatting, runner
from parlance.pipeline.locale_formatting import LocaleFormatter, format_text, formatter_for
from parlance.pipeline.runner import TranslationPipeline
from parlance.profiles import get_profile
from parlance.profiles.translationese import GenreEntry, TranslationesePack, load_pack
from parlance.prompt_template import PromptBuilder
from parlance.refine.critic import MqmCritic
from parlance.refine.refiner import Refiner
from parlance.scoring.gates import gate_input, run_gates
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from parlance.translators.base import ChatModel
from tests.eval_runs import SMOKE, eval_run
from tests.fakes import FakeChatModel, ScriptedChatModel

ROOT = Path(__file__).resolve().parents[2]
PROMPTS_DIR = ROOT / "src" / "parlance" / "prompts"
EN, TH = get_profile("en"), get_profile("th")
THAI_DIGITS = "๐๑๒๓๔๕๖๗๘๙"
STATUTE = GenreEntry(digits=THAI_DIGITS, list_item_end="")
FORMATTED = ["glossary", "locale_formatting"]


def _format(text: str, entry: GenreEntry = STATUTE) -> str:
    return format_text(text, entry).text


# --- The rule -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ตามมาตรา 27/1 และมาตรา 54", "ตามมาตรา ๒๗/๑ และมาตรา ๕๔"),
        ("(3) เงินที่ได้รับตามมาตรา 85/3;", "(๓) เงินที่ได้รับตามมาตรา ๘๕/๓"),
        ("ไม่เกิน 1,234.50 บาท เวลา 14:30 น.", "ไม่เกิน ๑,๒๓๔.๕๐ บาท เวลา ๑๔:๓๐ น."),
        ("วันที่ 1 มีนาคม 2570", "วันที่ ๑ มีนาคม ๒๕๗๐"),
        ("มาตรา ๕ และ 6", "มาตรา ๕ และ ๖"),  # already part Thai
        ("มาตรา ５", "มาตรา ๕"),  # any script's decimal digits: here full-width
        ("5 m²", "๕ m²"),  # a superscript is not a decimal digit
    ],
)
def test_digits_become_the_genres(text: str, expected: str) -> None:
    assert _format(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "กรมธรรม์ POL-2024-000123",
        "มาตรฐาน ISO9001",
        "เลขที่ 12-AB/2567",
        "ดู https://example.org/v2/3 ก่อน",
        "ดู [ที่นี่](https://example.org/5)",
        "ติดต่อ a1.b2@example.org",
        "ใช้ `x = 5;` ก่อน",
        "```\nx = 5;\n```",
        "ชื่อ {0} และ {{1}} และ %1$s",
        '<a id="5">ที่นี่</a>',
        "{count, plural, =1 {กรมธรรม์}}",
        "&#39;ข้อความ&#39;",
        "ก &amp;",  # an entity's semicolon ends no list item
    ],
)
def test_codes_and_markup_are_left_alone(text: str) -> None:
    result = format_text(text, STATUTE)
    assert (result.text, result.digits_changed, result.list_ends_changed) == (text, 0, 0)


def test_the_gates_cannot_see_a_damaged_code_so_the_rule_must_protect_it() -> None:
    source, damaged = "Policy POL-2024-000123 applies.", "กรมธรรม์ POL-๒๐๒๔-๐๐๐๑๒๓ มีผล"
    assert worse_gates(source, "กรมธรรม์ POL-2024-000123 มีผล", damaged, EN, TH) == []


@pytest.mark.parametrize(
    ("text", "end", "expected"),
    [
        ("ก;", "", "ก"),
        ("ก ;  ", "", "ก"),
        ("ก；", "", "ก"),  # full-width
        ("ก;\nข;", "", "ก\nข"),
        ("ก;", ".", "ก."),
        ("ก;", ";", "ก;"),
        ("ก; ข", "", "ก; ข"),  # not an ending
        ("ก", ".", "ก"),  # nothing is added where the model wrote no ";"
        (";", "", ";"),  # never leaves a segment empty
        ("ก;", None, "ก;"),
    ],
)
def test_a_semicolon_that_ends_an_item_becomes_the_genres_ending(
    text: str, end: str | None, expected: str
) -> None:
    result = format_text(text, GenreEntry(list_item_end=end))
    assert result.text == expected
    assert (result.list_ends_changed > 0) == (text != expected)


def test_changes_are_counted_and_a_second_pass_makes_none() -> None:
    first = format_text("(3) ภายใน 60 วัน;", STATUTE)
    assert (first.digits_changed, first.list_ends_changed) == (3, 1)
    second = format_text(first.text, STATUTE)
    assert (second.text, second.digits_changed, second.list_ends_changed) == (first.text, 0, 0)


def test_native_statute_text_is_already_as_the_rule_writes_it() -> None:
    items = load_dataset(ROOT / "data" / "public" / "v0.3" / "test_set.jsonl")
    references = [i.reference for i in items if i.target_lang == "th"]
    assert references
    assert [r for r in references if _format(r) != r] == []


@pytest.mark.parametrize(
    ("source", "draft"),
    [
        ("(3) money received under section 85/3;", "(3) เงินที่ได้รับตามมาตรา 85/3;"),
        ("Pay 1.5 million baht by 14:30.", "ชำระ 1.5 ล้านบาท ภายในเวลา 14:30 น."),
        ("It applies from 1 March 2027.", "ใช้บังคับตั้งแต่วันที่ 1 มีนาคม 2570"),
        ("Sections 66 and 67 set it at 25 percent.", "มาตรา 66 และ 67 กำหนดไว้ร้อยละ 25"),
        ("Policy POL-2024-000123 of ABC Insurance.", "กรมธรรม์ POL-2024-000123 ของ ABC Insurance"),
    ],
)
def test_the_facts_and_identifiers_gates_pass_on_formatted_text(source: str, draft: str) -> None:
    text = _format(draft)
    assert text != draft or "POL" in draft
    run = run_gates(gate_input(source, text, EN, TH))
    assert {r.gate: r.passed for r in run.document if r.gate in ("facts", "identifiers")} == {
        "facts": True,
        "identifiers": True,
    }


# --- Which entry applies --------------------------------------------------------------------


def test_the_formatter_needs_an_entry_that_has_formatting() -> None:
    statute = formatter_for(TH, "legislation")
    assert statute is not None
    pack = load_pack("th")
    assert pack is not None
    assert (statute.report.genre, statute.report.pack) == ("legislation", pack.pack_id)
    assert statute.report.pack_status == "unreviewed"
    assert formatter_for(TH, None) is None
    assert formatter_for(TH, "poetry") is None
    assert formatter_for(EN, "legislation") is None  # no pack


def _use_pack(monkeypatch: pytest.MonkeyPatch, code: str, entry: GenreEntry) -> None:
    """Give language ``code``, and only it, a pack whose `legislation` entry is ``entry``."""
    thai = load_pack("th")
    assert thai is not None
    pack: TranslationesePack = thai.model_copy(
        update={"language": code, "genres": {"legislation": entry}}
    )
    for module in (locale_formatting, runner):
        monkeypatch.setattr(
            module, "pack_for", lambda profile: pack if profile.code == code else None
        )


def test_an_entry_without_formatting_formats_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_pack(monkeypatch, "th", GenreEntry())
    assert formatter_for(TH, "legislation") is None


# --- In the pipeline ------------------------------------------------------------------------


def _translate(
    chat: ChatModel,
    features: list[str] | None = None,
    *,
    text: str = "(3) money received under section 85/3;",
    source: str = "en",
    target: str = "th",
    genre: str | None = "legislation",
    critic: ChatModel | None = None,
) -> TranslationResult:
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository([]),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=chat,
        rewriter=Rewriter(PROMPTS_DIR),
        critic=MqmCritic(critic, PROMPTS_DIR) if critic is not None else None,
        refiner=Refiner(PROMPTS_DIR) if critic is not None else None,
    )
    request = TranslationRequest(
        text=text,
        source_lang=source,
        target_lang=target,
        mode=Mode.GLOSSARY,
        features=features or FORMATTED,
        genre=genre,
    )
    return pipeline.translate(request)


DRAFT = "(3) เงินที่ได้รับตามมาตรา 85/3;"


def _writes(text: str) -> FakeChatModel:
    return FakeChatModel(reply=lambda _: text)


def test_thai_legislation_gets_thai_numerals_and_no_final_semicolon() -> None:
    result = _translate(_writes(DRAFT))
    assert result.text == "(๓) เงินที่ได้รับตามมาตรา ๘๕/๓"
    assert result.facts is not None
    assert result.facts.issues == []
    [signal] = result.segment_signals
    assert signal.translation == result.text  # the checks saw the formatted text
    report = result.locale_formatting
    assert report is not None
    assert (report.genre, report.digits_changed, report.list_ends_changed) == ("legislation", 4, 1)
    assert not [w for w in result.warnings if "genre" in w]


@pytest.mark.parametrize(
    ("features", "fields", "warning"),
    [
        (["glossary"], {}, "changes nothing without"),  # the flag is off
        (FORMATTED, {"genre": None}, "locale_formatting changes nothing without a genre"),
        (FORMATTED, {"genre": "poetry"}, "no 'poetry' genre entry for th"),
        (FORMATTED, {"source": "th", "target": "en"}, "no 'legislation' genre entry for en"),
    ],
)
def test_without_a_formatting_entry_the_text_is_byte_identical(
    features: list[str], fields: dict[str, Any], warning: str
) -> None:
    result = _translate(_writes(DRAFT), features, **fields)
    assert result.text == DRAFT
    assert result.locale_formatting is None
    assert len([w for w in result.warnings if warning in w]) == 1


def test_an_entry_without_formatting_changes_nothing_and_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_pack(monkeypatch, "th", GenreEntry())
    result = _translate(_writes(DRAFT))
    assert result.text == DRAFT
    assert result.locale_formatting is None
    assert [w for w in result.warnings if "has no formatting" in w]


def test_another_languages_entry_works_the_same(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_pack(monkeypatch, "ja", GenreEntry(digits="０１２３４５６７８９", list_item_end="。"))
    result = _translate(_writes("第85条の金銭;"), target="ja", text="money under Article 85;")
    assert result.text == "第８５条の金銭。"


def test_an_answer_with_broken_numbering_is_formatted_whole() -> None:
    result = _translate(FakeChatModel(reply=lambda _: DRAFT, keep_numbers=False))
    assert result.text == "(๓) เงินที่ได้รับตามมาตรา ๘๕/๓"


def test_a_rewrite_that_only_differs_in_formatting_is_not_a_rewrite() -> None:
    answers = iter([f"[1] {DRAFT}", f"[1] {DRAFT}"])
    chat = ScriptedChatModel(lambda _: next(answers))
    result = _translate(chat, [*FORMATTED, "naturalize"])
    assert result.text == "(๓) เงินที่ได้รับตามมาตรา ๘๕/๓"
    assert result.naturalize is not None
    assert result.naturalize.draft == result.text  # the rewrite started from formatted text
    assert "๘๕/๓" in chat.prompts[1][1]
    assert result.naturalize.rewritten == 0


def test_a_kept_rewrite_is_formatted() -> None:
    answers = iter([f"[1] {DRAFT}", "[1] (3) เงินซึ่งได้รับตามมาตรา 85/3;"])
    result = _translate(ScriptedChatModel(lambda _: next(answers)), [*FORMATTED, "naturalize"])
    assert result.naturalize is not None
    assert result.naturalize.accepted == 1
    assert result.text == "(๓) เงินซึ่งได้รับตามมาตรา ๘๕/๓"


def _critic() -> ScriptedChatModel:
    error = {"span": "เงิน", "category": "fluency", "severity": "major", "explanation": "wording"}
    answer = {"segments": [{"n": 1, "errors": [error]}]}
    return ScriptedChatModel(json.dumps(answer, ensure_ascii=False), name="fake/critic")


@pytest.mark.parametrize(("refined", "changed"), [("(3) เงินซึ่งได้รับตามมาตรา 85/3;", 1), (DRAFT, 0)])
def test_a_refined_segment_is_formatted(refined: str, changed: int) -> None:
    answers = iter([f"[1] {DRAFT}", f"[1] {refined}"])
    chat = ScriptedChatModel(lambda _: next(answers))
    result = _translate(chat, [*FORMATTED, "refine"], critic=_critic())
    assert len(chat.prompts) == 2
    assert result.text == _format(refined)
    assert result.refine is not None
    assert result.refine.refined == changed


def test_the_report_adds_up_every_answer() -> None:
    formatter = formatter_for(TH, "legislation")
    assert isinstance(formatter, LocaleFormatter)
    assert [formatter.apply(t) for t in ("ข้อ 1;", "ข้อ 23")] == ["ข้อ ๑", "ข้อ ๒๓"]
    assert (formatter.report.digits_changed, formatter.report.list_ends_changed) == (3, 1)


# --- Eval -------------------------------------------------------------------------------------


def test_eval_records_the_packs_that_formatted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    extra = ("--features", ",".join(FORMATTED), "--genre", "legislation")
    run_dir = eval_run(tmp_path, monkeypatch, modes="glossary", extra=extra, chat=FakeChatModel())
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["genre"] == "legislation"
    assert manifest["locale_formatting"]["packs"]["th"]["status"] == "unreviewed"
    assert manifest["compare"] == [["llm[glossary+locale_formatting]", "glossary"]]


def test_eval_refuses_formatting_with_no_genre() -> None:
    options = ["--features", ",".join(FORMATTED)]
    result = CliRunner().invoke(cli.app, ["eval", "--set", str(SMOKE), *options])
    assert result.exit_code == 2
    assert "locale_formatting needs" in result.output  # CI colours the option name after it
