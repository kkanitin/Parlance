"""Locale formatting by rule (PAR-236): a genre entry's digits and list-item ending, applied to
the model's answers before the checks. On for a named mode with a genre (ADR 0016) or when
asked for, and only where the entry has some."""

import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from parlance import cli
from parlance.eval.dataset import load_dataset
from parlance.eval.runner import eval_request
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import DefinedTerm, Mode, TranslationRequest, TranslationResult
from parlance.naturalize.guard import worse_gates
from parlance.naturalize.rewriter import Rewriter
from parlance.pipeline import locale_formatting, runner
from parlance.pipeline.locale_formatting import LocaleFormatter, format_text, formatter_for
from parlance.pipeline.modes import mode_variant, resolve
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
    return format_text(text, entry, TH.function_words()).text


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
        # An amount that touches a Latin code or unit is left whole, never half converted.
        "จ่าย USD1,234.50 บาท",
        "THB1,000,000",
        "1,000,000THB",
        "หนัก 1,500kg",
        # A code whatever joins its parts.
        "POL‑2024‑000123",  # non-breaking hyphens
        "POL–2024–000123",  # en dashes
        "POL#2024-01",
        "POL--2024--01",
        "POL(2024)01",
        "Café2024",
        r"C:\2024\05\a.pdf",
        # Links with parentheses, without a scheme, or with Thai in the path.
        "https://en.wikipedia.org/wiki/Foo_(2020)",
        "[ที่นี่](https://x.org/Foo_(5))",
        "[ที่นี่](เอกสาร/หน้า_(5))",
        "https://th.wikipedia.org/wiki/กฎหมาย_(พ.ศ._2535)",
        "www.oic.or.th/law?id=85&page=3",
        "www.oic.or.th/law?id=85&amp;page=3",
        "oic.or.th/กฎหมาย/85#ข้อ-3",
        "ftp://example.org/กฎหมาย/85",
        # Placeholders with a type or a format.
        "{0, plural, one {x} other {y}}",
        "{0:.2f}",
        "{0:,}",
        "{0!r}",
        "{n, number, 0.00}",
        "{0,10:0.00}",
        "{{ amount | round(2) }}",
        "%1$,.2f",
        # Code that lost its line breaks, or never closed.
        "ใช้ ``` x = 5; ```",
        "``` x = 5;",
    ],
)
def test_codes_and_markup_are_left_alone(text: str) -> None:
    result = format_text(text, STATUTE)
    assert (result.text, result.digits_changed, result.list_ends_changed) == (text, 0, 0)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("<b>มาตรา 5</b>", "<b>มาตรา ๕</b>"),  # a tag's letters are no code
        ("<li>5</li>", "<li>๕</li>"),
        ("|ABC|5|", "|ABC|๕|"),
        ("[มาตรา 5](https://x.org/5)", "[มาตรา ๕](https://x.org/5)"),
        ("(ดู https://x.org/5)มาตรา 5", "(ดู https://x.org/5)มาตรา ๕"),
        ("ABC Insurance (5)", "ABC Insurance (๕)"),
        ("5%", "๕%"),
        ("พ.ศ.2535", "พ.ศ.๒๕๓๕"),
        ("{0, plural, other {5 ฉบับ}}", "{0, plural, other {๕ ฉบับ}}"),
        ("ABC-5;", "ABC-5"),  # a code is protected, the ending after it is not
    ],
)
def test_ordinary_numbers_next_to_markup_and_codes_are_converted(text: str, expected: str) -> None:
    assert _format(text) == expected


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


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # A list the numbered answer put on one line.
        (
            "(1) เบี้ยประกันภัย; (2) ค่าปรับ; และ (3) เงินอื่น;",
            "(๑) เบี้ยประกันภัย (๒) ค่าปรับ และ (๓) เงินอื่น",
        ),
        ("เงินดังต่อไปนี้ (ก) เบี้ย;(ข) ค่าปรับ", "เงินดังต่อไปนี้ (ก) เบี้ย (ข) ค่าปรับ"),
        ("1. เบี้ย; 2. ค่าปรับ", "๑. เบี้ย ๒. ค่าปรับ"),
        ("(2) ค่าปรับ; และ", "(๒) ค่าปรับ และ"),
        ("(1) ก; หรือ\n(2) ข;", "(๑) ก หรือ\n(๒) ข"),
        ("<li>เบี้ย;</li><li>ค่าปรับ;</li>", "<li>เบี้ย</li><li>ค่าปรับ</li>"),
        ("**เบี้ย;**", "**เบี้ย**"),
        ("| เบี้ย; | ค่าปรับ; |", "| เบี้ย | ค่าปรับ |"),
        # Not endings: a clause, a list of references, a word that only looks like "and".
        ("เบี้ย; และค่าปรับ", "เบี้ย; และค่าปรับ"),
        ("(1) เบี้ย; ค่าปรับ", "(๑) เบี้ย; ค่าปรับ"),
        ("ตามมาตรา 5 (1); (2) และ (3)", "ตามมาตรา ๕ (๑); (๒) และ (๓)"),
        ("| ; |", "| ; |"),
    ],
)
def test_an_item_ends_before_the_next_marker_or_closing_markup(text: str, expected: str) -> None:
    assert _format(text) == expected


def test_an_inline_ending_keeps_the_space_and_is_counted() -> None:
    result = format_text("(1) ก; (2) ข;", GenreEntry(list_item_end="。"))
    assert (result.text, result.list_ends_changed) == ("(1) ก。 (2) ข。", 2)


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
    assert statute.report.pack_status == "self-reviewed"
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
    mode: Mode | None = None,
    critic: ChatModel | None = None,
    defined_terms: list[DefinedTerm] | None = None,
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
        mode=mode or Mode.GLOSSARY,
        features=None if mode is not None else features or FORMATTED,
        genre=genre,
        defined_terms=defined_terms,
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


def test_a_named_mode_formats_by_default_when_a_genre_is_named() -> None:
    result = _translate(_writes(DRAFT), mode=Mode.FULL)
    assert result.mode == "full"
    assert result.text == "(๓) เงินที่ได้รับตามมาตรา ๘๕/๓"
    assert result.locale_formatting is not None
    assert result.naturalize is None


@pytest.mark.parametrize(
    ("fields", "warnings"),
    [
        ({"genre": None}, []),
        ({"genre": "poetry"}, ["no 'poetry' genre entry for th"]),
        ({"source": "th", "target": "en"}, ["no 'legislation' genre entry for en"]),
    ],
)
def test_a_named_mode_with_nothing_to_format_by_is_unchanged(
    fields: dict[str, Any], warnings: list[str]
) -> None:
    result = _translate(_writes(DRAFT), mode=Mode.FULL, **fields)
    assert result.text == DRAFT
    assert result.locale_formatting is None
    said = [w for w in result.warnings if "genre" in w]
    assert len(said) == len(warnings)
    assert all(start in w for start, w in zip(warnings, said, strict=True))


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


def test_a_defined_term_with_a_year_is_found_in_the_formatted_text() -> None:
    act = DefinedTerm(
        source_term="the Act",
        target_term="พระราชบัญญัติประกันชีวิต พ.ศ. 2535",
        origin="proposed",
    )
    result = _translate(
        _writes("ตามพระราชบัญญัติประกันชีวิต พ.ศ. 2535"),
        [*FORMATTED, "defined_terms"],
        text="Under the Act.",
        defined_terms=[act],
    )
    assert "พ.ศ. ๒๕๓๕" in result.text
    assert result.defined_terms is not None
    assert (result.defined_terms.hit, result.defined_terms.missed) == (["the Act"], [])


def test_an_answer_with_broken_numbering_is_formatted_whole() -> None:
    result = _translate(FakeChatModel(reply=lambda _: DRAFT, keep_numbers=False))
    assert result.text == "(๓) เงินที่ได้รับตามมาตรา ๘๕/๓"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Use this:\n```\nx = 5;\n\ny = 6;\n```\n\nSection 7;",
            "Use this: ``` x = 5;\n\ny = 6; ```\n\nSection ๗",
        ),
        ("Run `a = 1. B = 2;` in 5 days.", "Run `a = 1. B = 2;` in ๕ days."),
    ],
)
def test_code_split_over_segments_is_left_alone(text: str, expected: str) -> None:
    echo = FakeChatModel(reply=lambda source: source)
    result = _translate(echo, text=text)
    assert result.segments > 1
    assert result.text == expected


def test_a_refined_segment_inside_split_code_is_left_alone() -> None:
    # Only the flagged second segment is sent back: the code opens in the first.
    source = "Run `a = 1. B = 2;` now."
    answers = iter(["[1] ใช้ `a = 1.\n[2] B = 2;` เงิน", "[1] ใช้ `a = 1.\n[2] B = 2;` เงินตรา 5"])
    error = {"span": "เงิน", "category": "fluency", "severity": "major", "explanation": "wording"}
    critique = {"segments": [{"n": 1, "errors": []}, {"n": 2, "errors": [error]}]}
    critic = ScriptedChatModel(json.dumps(critique, ensure_ascii=False), name="fake/critic")
    chat = ScriptedChatModel(lambda _: next(answers))
    result = _translate(chat, [*FORMATTED, "refine"], text=source, critic=critic)
    assert result.refine is not None
    assert result.text.startswith("ใช้ `a = 1. B = 2;`")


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
    assert manifest["locale_formatting"]["packs"]["th"]["status"] == "self-reviewed"
    assert manifest["compare"] == [["llm[glossary+locale_formatting]", "glossary"]]


def test_an_eval_variant_runs_exactly_its_modes_features() -> None:
    """A baseline that formatted by default would hide what `locale_formatting` changes."""
    [item, *_] = load_dataset(SMOKE)
    request = eval_request(item, mode_variant(Mode.FULL)).model_copy(
        update={"genre": "legislation"}
    )
    assert not resolve(request).features.locale_formatting


def test_eval_refuses_formatting_with_no_genre() -> None:
    options = ["--features", ",".join(FORMATTED)]
    result = CliRunner().invoke(cli.app, ["eval", "--set", str(SMOKE), *options])
    assert result.exit_code == 2
    assert "locale_formatting needs" in result.output  # CI colours the option name after it
