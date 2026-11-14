"""The Markdown source (PAR-121): only prose reaches the model, the structure is kept."""

from pathlib import Path

import pytest
from markdown_it import MarkdownIt

from parlance.config import PROJECT_ROOT
from parlance.pipeline.output_check import MARKDOWN_OUTPUT_WARNING, check_output
from parlance.profiles import get_profile
from parlance.sources.markdown import (
    MarkdownSource,
    MarkdownSourceError,
    MarkdownTokenError,
    parse_markdown,
    protect,
    restore,
)

SAMPLE = """# Title

Intro with `code`, a [link](docs/a.md#part "Title") and **bold +3.3 [+2.6, +4.0]**.
It wraps onto a second line.

![Alt text](docs/images/x.jpg)

- **Item one** see <https://example.com> and https://example.org/page.
  continued here
  - nested item with <br/> html
1. Numbered item

```bash
uv run parlance translate "not prose"
```

<!-- a comment
over lines -->
<a id="anchor"></a>

> Quoted text.

| Set | Items | Status |
|---|---:|---|
| [`code-set`](data/x.md) v0.2 | 622 | **LLM-reviewed** |
| a `x|y` pipe | 1 | unreviewed |

[ref]: https://example.com
---
"""


def _markdown_files() -> list[Path]:
    return [PROJECT_ROOT / "README.md", *sorted((PROJECT_ROOT / "docs").glob("*.md"))]


@pytest.mark.parametrize("path", _markdown_files(), ids=lambda p: p.name)
def test_untranslated_slots_give_the_file_back_byte_for_byte(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    markdown = parse_markdown(text)
    assert markdown.render([slot.text for slot in markdown.slots]) == text
    assert markdown.render([None] * len(markdown.slots)) == text


def test_only_prose_is_sent_and_structure_stays_out_of_the_text() -> None:
    markdown = parse_markdown(SAMPLE)
    texts = [slot.text for slot in markdown.slots]
    assert texts == [
        "Title",
        "Intro with {{1}}, a {{2}}link{{3}} and **bold +3.3 [+2.6, +4.0]**. "
        "It wraps onto a second line.",
        "{{1}}Alt text{{2}}",
        "**Item one** see {{1}} and {{2}}. continued here",
        "nested item with {{1}} html",
        "Numbered item",
        "Quoted text.",
        "Set",
        "Items",
        "Status",
        "{{1}}{{2}}{{3}} v0.2",
        "622",
        "**LLM-reviewed**",
        "a {{1}} pipe",
        "1",
        "unreviewed",
    ]
    joined = "\n".join(texts)
    for structure in ("uv run", "docs/a.md", "https://", "<!--", "anchor", "|", "```", "- "):
        assert structure not in joined
    assert markdown.slots[1].tokens == ("`code`", "[", '](docs/a.md#part "Title")')
    assert markdown.slots[0].kind == "title"
    assert markdown.slots[3].kind == "list_item"
    assert markdown.slots[8].kind == "table_cell"
    assert markdown.slots[3].path == ("Title",)


def test_blocks_carry_the_slot_text_kind_and_heading_path() -> None:
    document = MarkdownSource(SAMPLE, name="sample.md").load()
    assert document.source_name == "sample.md"
    assert document.blocks[1].text.startswith("Intro with {{1}}")
    assert document.blocks[1].path == ["Title"]
    assert document.blocks[1].metadata == {"markdown_slot": "1"}


def _parser() -> MarkdownIt:
    return MarkdownIt("commonmark").enable(["table", "strikethrough"])


def _tokens(markdown: str) -> list[tuple[str, str, int]]:
    """Block structure as markdown-it sees it (type, tag, nesting), inline text aside."""
    return [(t.type, t.tag, t.nesting) for t in _parser().parse(markdown)]


@pytest.mark.parametrize("path", _markdown_files()[:1], ids=lambda p: p.name)
def test_translated_markdown_keeps_the_same_structure(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    markdown = parse_markdown(text)
    translated = markdown.render([f"แปล {slot.text} แล้ว" for slot in markdown.slots])
    assert translated != text
    assert _tokens(translated) == _tokens(text)
    links = [t for t in _parser().parse(text) if t.type == "inline"]
    new_links = [t for t in _parser().parse(translated) if t.type == "inline"]
    hrefs = [c.attrs.get("href") for t in links for c in t.children or [] if c.type == "link_open"]
    new_hrefs = [
        c.attrs.get("href") for t in new_links for c in t.children or [] if c.type == "link_open"
    ]
    assert new_hrefs == hrefs


def test_the_sample_translates_into_valid_markdown_with_its_code_untouched() -> None:
    markdown = parse_markdown(SAMPLE)
    translated = markdown.render([f"T {slot.text}" for slot in markdown.slots])
    assert _tokens(translated) == _tokens(SAMPLE)
    assert 'uv run parlance translate "not prose"' in translated
    assert 'T Intro with `code`, a [T link](docs/a.md#part "Title")' not in translated
    assert 'a [link](docs/a.md#part "Title")' in translated
    assert "| T [`code-set`](data/x.md) v0.2 | T 622 |" in translated
    assert "|---|---:|---|" in translated


def test_a_translation_that_loses_or_repeats_a_token_is_refused() -> None:
    _text, tokens = protect("See [the docs](a.md) and `x`.")
    assert restore("ดู {{1}}เอกสาร{{2}} และ {{3}}", tokens) == "ดู [เอกสาร](a.md) และ `x`"
    for broken in ("ดู {{1}}เอกสาร และ {{3}}", "{{1}}{{1}}{{2}}{{3}}", "{{1}}{{2}}{{3}}{{4}}"):
        with pytest.raises(MarkdownTokenError):
            restore(broken, tokens)
    markdown = parse_markdown("See [the docs](a.md).\n")
    with pytest.raises(MarkdownTokenError):
        markdown.render(["ดูเอกสาร"])


def test_tokens_survive_profile_normalisation() -> None:
    for code in ("th", "ja", "vi", "en"):
        assert "{{12}}" in get_profile(code).normalize("ก {{12}} ข")


def test_prose_that_already_holds_a_token_is_refused() -> None:
    with pytest.raises(MarkdownSourceError):
        parse_markdown("Write {{1}} in a template.\n")


def test_output_check_does_not_flag_markdown_the_source_already_had() -> None:
    markdown = parse_markdown((PROJECT_ROOT / "README.md").read_text(encoding="utf-8"))
    english, thai = get_profile("en"), get_profile("th")
    for slot in markdown.slots:
        assert MARKDOWN_OUTPUT_WARNING not in check_output(slot.text, slot.text, english, thai)
