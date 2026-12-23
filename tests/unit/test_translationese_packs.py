"""Translationese packs (PAR-219): the schema, the no-pack fallback, the Thai pack's own
checks, and the pack in the naturalize prompt behind the `language_pack` feature."""

import csv
import json
import re
from pathlib import Path
from typing import Any

import pytest

from parlance.eval.cli import _naturalize_manifest
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import Mode, TranslationRequest
from parlance.naturalize.rewriter import Rewriter
from parlance.pipeline.modes import feature_variant, mode_variant
from parlance.pipeline.runner import TranslationPipeline
from parlance.profiles import get_profile
from parlance.profiles.registry import available_languages
from parlance.profiles.translationese import (
    PACKS,
    Category,
    TranslationesePack,
    TranslationesePackError,
    load_pack,
    pack_for,
    packs_info,
    parse_pack,
    pattern_hits,
    shipped_languages,
)
from parlance.prompt_template import PromptBuilder
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from tests.fakes import FakeChatModel

ROOT = Path(__file__).resolve().parents[2]
PROMPTS_DIR = ROOT / "src" / "parlance" / "prompts"
PUBLIC_DATA = ROOT / "data" / "public"
THAI_REVIEW = ROOT / "docs" / "results" / "2026-12-23-thai-pack-review"
TH = get_profile("th")


def _shipped(code: str) -> TranslationesePack:
    pack = load_pack(code)
    assert pack is not None
    return pack


TH_PACK = _shipped("th")

MINIMAL: dict[str, Any] = {
    "language": "xx",
    "version": 1,
    "review": {"status": "unreviewed"},
    "patterns": [
        {
            "id": "one",
            "category": "calques",
            "avoid": "a",
            "prefer": "b",
            "examples": [{"before": "a", "after": "b"}],
        }
    ],
}


def _pack(**changes: Any) -> str:
    return json.dumps({**MINIMAL, **changes})


# --- Schema and loading -----------------------------------------------------------------


def test_a_minimal_pack_parses_and_has_no_native_examples() -> None:
    pack = parse_pack(_pack(), "xx")
    assert pack.patterns[0].category is Category.CALQUES
    assert pack.native_examples == []
    assert pack.native_example_for("insurance") is None
    assert re.fullmatch(r"xx\.v1@[0-9a-f]{8}", pack.pack_id)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"language": "th"}, "says language 'th'"),
        ({"review": {"status": "reviewed"}}, "needs a reviewer and a date"),
        ({"review": {"status": "self-reviewed"}}, "self-reviewed pack needs a reviewer"),
        ({"patterns": []}, "patterns"),
        ({"patterns": [{**MINIMAL["patterns"][0], "category": "other"}]}, "category"),
        ({"patterns": [{**MINIMAL["patterns"][0], "regex": "("}]}, "does not compile"),
        ({"patterns": [{**MINIMAL["patterns"][0], "examples": []}]}, "examples"),
        ({"patterns": MINIMAL["patterns"] * 2}, "pattern ids repeat"),
        ({"extra": 1}, "extra"),
    ],
)
def test_a_broken_pack_is_refused(changes: dict[str, Any], message: str) -> None:
    with pytest.raises(TranslationesePackError, match=message):
        parse_pack(_pack(**changes), "xx")


def test_a_reviewed_pack_names_its_reviewer_and_date() -> None:
    review = {"status": "reviewed", "reviewer": "A Reviewer", "reviewed_on": "2026-12-20"}
    assert parse_pack(_pack(review=review), "xx").review.status == "reviewed"


def test_a_language_with_no_file_has_no_pack(tmp_path: Path) -> None:
    assert load_pack("xx", tmp_path) is None
    (tmp_path / "xx.json").write_text(_pack(), encoding="utf-8")
    pack = load_pack("xx", tmp_path)
    assert pack is not None
    assert pack.language == "xx"


def test_every_shipped_pack_is_a_registered_language_and_others_fall_back() -> None:
    assert shipped_languages() == ["th"]
    assert set(shipped_languages()) <= set(available_languages())
    for code in available_languages():
        pack = pack_for(get_profile(code))
        assert (pack is not None) is (code in shipped_languages()), code
    assert set(packs_info()) == {"th"}


def test_pack_files_are_utf8_json_with_the_same_content_as_parsed() -> None:
    for code in shipped_languages():
        raw = (PACKS / f"{code}.json").read_bytes()
        assert json.loads(raw.decode("utf-8"))["language"] == code
        assert b"\\u0e" not in raw  # Thai written as text, so a reviewer can read it


# --- The Thai pack ----------------------------------------------------------------------


def test_the_thai_pack_says_it_was_reviewed_by_the_owner_not_independently() -> None:
    assert TH_PACK.version == 3
    assert (TH_PACK.review.status, TH_PACK.review.reviewer) == ("self-reviewed", "project owner")
    assert TH_PACK.info()["status"] == "self-reviewed"


def test_every_thai_entry_was_decided_and_the_decisions_are_applied() -> None:
    record = json.loads((THAI_REVIEW / "entries.json").read_text(encoding="utf-8"))
    with (THAI_REVIEW / "decisions.csv").open(encoding="utf-8", newline="") as file:
        decisions = {row["entry"]: row["decision"] for row in csv.DictReader(file)}
    assert list(decisions) == record["entries"]
    # One entry was dropped, and replaced with a pair the owner approved.
    assert [e for e, d in decisions.items() if d != "keep"] == ["pair:literal_label:1"]
    kept = {e.split(":")[1] for e in decisions if e.startswith("pattern:")}
    assert kept == {p.id for p in TH_PACK.patterns}
    [label] = [p for p in TH_PACK.patterns if p.id == "literal_label"]
    assert [(e.before, e.after) for e in label.examples] == [("วันที่ของการเกิด", "วันเดือนปีเกิด")]


def test_the_thai_pack_covers_the_patterns_the_ticket_names() -> None:
    ids = {p.id for p in TH_PACK.patterns}
    assert {"passive_thuk", "nominal_chain", "relative_chain", "kept_pronoun"} <= ids
    assert {"padding_verb", "stiff_connector"} <= ids
    # Every general category has at least one Thai pattern.
    assert {p.category for p in TH_PACK.patterns} == set(Category)


@pytest.mark.parametrize("pattern", TH_PACK.patterns, ids=lambda p: p.id)
def test_each_counted_pattern_finds_its_before_and_not_its_after(pattern: Any) -> None:
    if pattern.regex is None:
        pytest.skip("not counted")
    one = TH_PACK.model_copy(update={"patterns": [pattern]})
    for example in pattern.examples:
        assert pattern_hits(one, TH, example.before) > 0, example.before
        assert pattern_hits(one, TH, example.after) == 0, example.after


def test_pattern_hits_run_on_normalized_text() -> None:
    one = TH_PACK.model_copy(
        update={"patterns": [p for p in TH_PACK.patterns if p.id == "padding_verb"]}
    )
    decomposed = "บริษัทจะทำการตรวจสอบ".replace("\u0e33", "\u0e4d\u0e32")  # sara am in two parts
    assert pattern_hits(one, TH, decomposed) == 1
    assert pattern_hits(one, TH, "ภายใน 5 วันทำการ") == 0  # business days, not padding
    assert pattern_hits(one, TH, "ผู้มีอำนาจกระทำการแทนบริษัท") == 0  # a legal verb


@pytest.mark.parametrize(
    "native",
    [
        "พระราชบัญญัติประกันชีวิต พ.ศ. ๒๕๓๕ ข้อ ๑. ให้",  # abbreviations, a Thai numeral
        "ภายในวันที่ ๑ ก.พ. ๒๕๖๗",
        "บริษัทซึ่งมีหน้าที่ชำระเงินที่ค้างอยู่",  # one relative clause
        "ขอบคุณที่ใช้บริการ",  # คุณ is not counted: a regex cannot see the register
        "คุณธรรมและบุญคุณ",
        "สำนักงาน คปภ. แจ้งว่า",  # abbreviations of two and three letters
        "บมจ. ไทยประกันชีวิต ออกกรมธรรม์",
        "บจก. เอบีซี",
        "ดร. สมชาย",
        "เด็กทำการบ้านทุกวัน",  # ทำการ in fixed compounds
        "เกษตรกรทำการเกษตร",
        "ร้านนี้ทำการค้ามานาน",
        "สินค้าราคาถูก และราคาถูกลงทุกปี",  # ถูก meaning cheap
        "ความรับผิดของบริษัทในการชดใช้",  # a possessor between the nouns
        "ในขณะที่รอผลการพิจารณา",  # ในขณะที่ for time, not a contrast
    ],
)
def test_ordinary_native_thai_is_not_counted(native: str) -> None:
    assert pattern_hits(TH_PACK, TH, native) == 0


@pytest.mark.parametrize(
    ("pattern_id", "translated"),
    [
        ("western_punctuation", "ผู้เอาประกันภัยต้องแจ้งบริษัท."),  # after a whole word
        ("western_punctuation", "ผม, คุณ และเขา"),  # a comma after a short word
        ("padding_verb", "บริษัทจะทำการตรวจสอบ"),
        ("passive_thuk", "กรมธรรม์ถูกออกโดยบริษัท"),
        ("nominal_chain", "ความล่าช้าในการชำระ"),
    ],
)
def test_translationese_next_to_the_native_cases_is_still_counted(
    pattern_id: str, translated: str
) -> None:
    one = TH_PACK.model_copy(
        update={"patterns": [p for p in TH_PACK.patterns if p.id == pattern_id]}
    )
    assert pattern_hits(one, TH, translated) == 1


def test_native_examples_are_sourced_and_not_in_any_test_set() -> None:
    assert len(TH_PACK.native_examples) >= 3
    corpus = " ".join(
        " ".join(path.read_text(encoding="utf-8").split())
        for path in sorted(PUBLIC_DATA.rglob("*"))
        if path.suffix in {".jsonl", ".json", ".csv"}
    )
    assert "ผู้เอาประกันภัย" in corpus  # the corpus is the Thai insurance data, read right
    for example in TH_PACK.native_examples:
        assert example.domain == "insurance"
        assert example.url.startswith("https://")
        assert example.licence
        assert example.source
        text = TH.normalize(example.text)
        for start in range(0, max(1, len(text) - 40), 10):
            assert text[start : start + 40] not in corpus, text[start : start + 40]


def test_the_native_example_is_chosen_by_domain() -> None:
    example = TH_PACK.native_example_for("insurance")
    assert example is TH_PACK.native_examples[0]
    assert TH_PACK.native_example_for(None) is None
    assert TH_PACK.native_example_for("software-docs") is None


def test_the_rendered_pack_has_one_line_per_pattern_with_its_example() -> None:
    lines = TH_PACK.render().splitlines()
    assert len(lines) == len(TH_PACK.patterns)
    first = TH_PACK.patterns[0]
    assert lines[0].startswith(f"- Avoid {first.avoid}; prefer {first.prefer}.")
    assert f'"{first.examples[0].before}" → "{first.examples[0].after}"' in lines[0]


# --- In the pipeline --------------------------------------------------------------------


def _pipeline(chat: FakeChatModel) -> TranslationPipeline:
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository([]),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=chat,
        rewriter=Rewriter(PROMPTS_DIR),
    )


def _rewrite_system(
    features: list[str], *, source: str = "en", target: str = "th", domain: str | None = None
) -> tuple[str, Any]:
    """The rewrite call's system message and the naturalize report."""
    chat = FakeChatModel(reply=lambda text: text)
    fields: dict[str, Any] = {} if domain is None else {"domain": domain}
    result = _pipeline(chat).translate(
        TranslationRequest(
            text="Read your policy.",
            source_lang=source,
            target_lang=target,
            mode=Mode.GLOSSARY,
            features=features,
            **fields,
        )
    )
    [_, (system, _)] = chat.prompts
    return system, result.naturalize


def test_the_pack_and_a_native_example_go_in_only_with_language_pack() -> None:
    without, plain = _rewrite_system(["glossary", "naturalize"])
    assert "Signs of translation" not in without
    assert "<<<" not in without
    assert plain.pack is None
    assert plain.pack_status is None
    assert not plain.native_example

    system, report = _rewrite_system(["glossary", "naturalize", "language_pack"])
    assert TH_PACK.render() in system
    assert TH_PACK.native_examples[0].text in system  # the request's domain is insurance
    assert system.startswith(without)  # the pack only adds to the cached system message
    assert report.pack == TH_PACK.pack_id
    assert report.pack_status == "self-reviewed"
    assert report.native_example


def test_no_domain_gets_the_patterns_but_no_native_example() -> None:
    system, report = _rewrite_system(["naturalize", "language_pack"], domain="")
    assert TH_PACK.render() in system
    assert "<<<" not in system
    assert report.pack == TH_PACK.pack_id
    assert not report.native_example


def test_a_target_with_no_pack_gets_the_general_categories_only() -> None:
    with_flag, report = _rewrite_system(["naturalize", "language_pack"], source="th", target="en")
    without, _ = _rewrite_system(["naturalize"], source="th", target="en")
    assert with_flag == without
    assert report.pack is None
    assert not report.native_example


def test_the_eval_manifest_lists_the_packs_only_with_a_language_pack_variant() -> None:
    info = {"template": "naturalize.v2@x"}
    natural = feature_variant(["naturalize"])
    packed = feature_variant(["naturalize", "language_pack"])
    assert _naturalize_manifest(None, [packed]) is None
    assert _naturalize_manifest(info, [mode_variant(Mode.FULL)]) is None
    assert _naturalize_manifest(info, [natural]) == info
    manifest = _naturalize_manifest(info, [natural, packed])
    assert manifest is not None
    assert manifest["packs"]["th"]["status"] == "self-reviewed"
    assert manifest["packs"]["th"]["id"] == TH_PACK.pack_id
