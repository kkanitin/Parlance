"""Translationese pattern rate (PAR-219): pack hits per 1,000 English-side words, offline."""

from pathlib import Path

import pytest

from parlance.eval.dataset import EvalItem
from parlance.eval.naturalness import FOLDER_NAME, Direction, PairedItem, load_reports
from parlance.eval.pattern_rate import (
    PatternRate,
    pattern_rates,
    render_rates,
    write_rates,
)
from parlance.profiles.translationese import load_pack

EN_TH = Direction("en", "th", "en-US", "th-TH", "insurance policy")
TH_EN = Direction("th", "en", "th-TH", "en-US", "insurance policy")
SOURCE = "The company will check the documents and inform the insured."  # 10 English words
TRANSLATED = "บริษัทจะทำการตรวจสอบเอกสารและมีการแจ้งผลให้ผู้เอาประกันภัยทราบ"  # ทำการ counts
NATIVE = "บริษัทจะตรวจสอบเอกสารแล้วแจ้งผลให้ผู้เอาประกันภัยทราบ"


def _eval_item(item_id: str, source_lang: str, target_lang: str, source: str) -> EvalItem:
    return EvalItem(
        id=item_id,
        source_lang=source_lang,
        target_lang=target_lang,
        domain="insurance",
        doc_id="d",
        source=source,
        reference="The company checks the documents and tells the insured.",
        origin="synthetic",
    )


def _paired(item_id: str, a: str | None, b: str | None, direction: Direction = EN_TH) -> PairedItem:
    pair = f"{direction.source_lang}->{direction.target_lang}"
    return PairedItem(item_id, pair, SOURCE, a, b, direction)


ITEMS = {
    "e1": _eval_item("e1", "en", "th", SOURCE),
    "e2": _eval_item("e2", "en", "th", SOURCE),
    "e3": _eval_item("e3", "en", "th", SOURCE),
    "t1": _eval_item("t1", "th", "en", NATIVE),
}


def test_hits_are_counted_on_both_sides_per_thousand_english_words() -> None:
    paired = [_paired("e1", TRANSLATED, NATIVE), _paired("e2", TRANSLATED, TRANSLATED)]
    [rate] = pattern_rates(paired, ITEMS)
    pack = load_pack("th")
    assert pack is not None
    assert (rate.pair, rate.pack, rate.pack_status) == ("en->th", pack.pack_id, "self-reviewed")
    assert (rate.items, rate.english_words) == (2, 20)
    assert (rate.hits_a, rate.hits_b) == (2, 1)
    assert rate.rate_a == pytest.approx(100.0)  # 2 hits in 20 words
    assert rate.rate_b == pytest.approx(50.0)
    assert rate.by_pattern_a["padding_verb"] == 2
    assert rate.by_pattern_b == {**dict.fromkeys(rate.by_pattern_b, 0), "padding_verb": 1}


def test_only_items_with_both_texts_count() -> None:
    paired = [_paired("e1", TRANSLATED, NATIVE), _paired("e3", None, TRANSLATED)]
    [rate] = pattern_rates(paired, ITEMS)
    assert (rate.items, rate.english_words, rate.hits_b) == (1, 10, 0)
    assert pattern_rates([_paired("e3", TRANSLATED, None)], ITEMS) == []


@pytest.mark.parametrize("blank", ["", "  \n"])
def test_blank_text_counts_as_no_text(blank: str) -> None:
    paired = [_paired("e1", TRANSLATED, NATIVE), _paired("e3", blank, TRANSLATED)]
    [rate] = pattern_rates(paired, ITEMS)
    assert (rate.items, rate.english_words, rate.hits_b) == (1, 10, 0)
    assert pattern_rates([_paired("e3", TRANSLATED, blank)], ITEMS) == []


def test_a_target_with_no_pack_gets_no_rate() -> None:
    paired = [_paired("t1", "The company checks.", "The company checks.", TH_EN)]
    assert pattern_rates(paired, ITEMS) == []
    assert render_rates([]) == []


def test_the_rates_are_rendered_and_written_beside_the_report_not_as_one(tmp_path: Path) -> None:
    rates = pattern_rates([_paired("e1", TRANSLATED, NATIVE)], ITEMS)
    lines = render_rates(rates)
    pack = load_pack("th")
    assert pack is not None
    assert any(line.startswith(f"| en->th | {pack.pack_id}") for line in lines)
    assert "(self-reviewed)" in "\n".join(lines)
    assert write_rates(tmp_path, "full__vs__reference", []) is None
    path = write_rates(tmp_path, "full__vs__reference", rates)
    assert path == tmp_path / FOLDER_NAME / "patterns" / "full__vs__reference.json"
    assert load_reports(tmp_path) == []  # naturalness/*.json only: the rates are not a report
    text = path.read_text(encoding="utf-8")
    assert TRANSLATED not in text  # ids and numbers only
    assert NATIVE not in text
    assert PatternRate.model_validate_json(text.strip()[1:-1].strip()) == rates[0]
