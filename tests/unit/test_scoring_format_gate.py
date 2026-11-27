"""L1 format gate: placeholders, markup, links, tables and code (PAR-223)."""

import json
from typing import Any

import pytest

from parlance.config import PROJECT_ROOT
from parlance.profiles.registry import get_profile
from parlance.scoring.format_gate import (
    balanced,
    compare_inline,
    inline_features,
    table_shapes,
)
from parlance.scoring.gates import format_gate, gate_input
from tests.scoring_fixtures import pairs_expecting

EN = get_profile("en")
TH = get_profile("th")


def _evidence(pair: dict[str, Any]) -> list[str]:
    data = gate_input(
        pair["source"],
        pair["translation"],
        get_profile(pair["source_lang"]),
        get_profile(pair["target_lang"]),
    )
    return sorted(evidence.kind for evidence in format_gate(data))


@pytest.mark.parametrize("pair", pairs_expecting("format"), ids=lambda p: p["id"])
def test_fixture_fails_the_right_format_check(pair: dict[str, Any]) -> None:
    assert _evidence(pair) == sorted(pair["expect"]["format"])


@pytest.mark.parametrize(
    ("text", "placeholders"),
    [
        ("Hello {name}, you owe {0}.", ["{0}", "{name}"]),
        ("Dear {{customer_name}}", ["{{customer_name}}"]),
        ("Paid %s of %1$d", ["%1$d", "%s"]),
        ("%(amount)s due", ["%(amount)s"]),
        ("a 10% discount and 5% off", []),  # not printf
        ("{count, plural, one {# claim} other {# claims}}", ["{count, plural}"]),
    ],
)
def test_placeholders(text: str, placeholders: list[str]) -> None:
    found = inline_features(text)
    assert sorted(value for (kind, value) in found.elements() if kind == "placeholder") == (
        placeholders
    )


def test_urls_and_code_are_compared_exactly_but_link_text_is_free() -> None:
    source = "See [the policy](https://example.com/policy) and run `parlance qa`."
    translated = "ดู[กรมธรรม์](https://example.com/policy) และเรียกใช้ `parlance qa`"
    assert compare_inline(source, translated) == []
    changed = "ดู[กรมธรรม์](https://example.com/terms) และเรียกใช้ `parlance qa`"
    assert sorted(compare_inline(source, changed)) == [
        ("extra", ("link", "https://example.com/terms")),
        ("missing", ("link", "https://example.com/policy")),
    ]


def test_balanced_tags() -> None:
    assert balanced("<b>premium</b> and <br> a <img src='x.png'/>")
    assert not balanced("<b>premium</i>")
    assert not balanced("<b>premium")


def test_table_shapes() -> None:
    table = "| Cover | Limit |\n|---|---|\n| Fire | 100,000 |\n| Flood | 50,000 |"
    assert table_shapes(table) == [[2, 2, 2, 2]]
    assert table_shapes("Cover Limit Fire 100,000") == []


def test_plain_text_passes_trivially() -> None:
    data = gate_input(
        "The insurer shall pay the sum insured within 30 days.",
        "ผู้รับประกันภัยต้องจ่ายจำนวนเงินเอาประกันภัยภายใน 30 วัน",
        EN,
        TH,
    )
    assert format_gate(data) == []


def test_statute_references_pass() -> None:
    """oic-insurance-acts@0.2 is plain statute text: no reference pair may fail."""
    path = PROJECT_ROOT / "data" / "public" / "v0.2" / "test_set.jsonl"
    failures = []
    for line in path.open(encoding="utf-8"):
        row = json.loads(line)
        data = gate_input(
            row["source"],
            row["reference"],
            get_profile(row["source_lang"]),
            get_profile(row["target_lang"]),
        )
        if format_gate(data):
            failures.append(row["id"])
    assert failures == []
