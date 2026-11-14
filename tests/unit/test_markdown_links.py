"""Every relative link in the repo's markdown resolves: the file exists, and an anchor
names a heading in it. Offline: files only, no URL is fetched (external links are skipped).

Anchors follow GitHub's heading slugs: lowercase, punctuation and symbols removed
(hyphens and underscores kept), spaces to hyphens, and "-1", "-2", … for repeats.
"""

import re
import unicodedata
from pathlib import Path
from urllib.parse import unquote

import pytest

from parlance.config import PROJECT_ROOT

ROOT_FILES = ("README.md", "AGENTS.md", "CLAUDE.md")
TREES = ("docs", "agent", "data/public")
# Run output under docs/results/ is generated (summary.md, flagging.md, …) and copied
# verbatim from runs/; only the hand-written README.md files there are checked.
GENERATED_TREE = "docs/results"

FENCE = re.compile(r"^(```|~~~)")
INLINE_CODE = re.compile(r"`[^`]*`")
LINK = re.compile(r"!?\[(?:[^\[\]]|\[[^\]]*\])*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
HEADING = re.compile(r"^#{1,6}\s+(.*?)\s*#*\s*$")
HTML_ID = re.compile(r"""<a\s+(?:id|name)=["']([^"']+)["']""")
EXTERNAL = re.compile(r"^[a-z][a-z0-9+.-]*:", re.IGNORECASE)


def markdown_files() -> list[Path]:
    files = [PROJECT_ROOT / name for name in ROOT_FILES if (PROJECT_ROOT / name).exists()]
    files += sorted(PROJECT_ROOT.glob("README.*.md"))  # generated translations (PAR-121)
    for tree in TREES:
        files += sorted((PROJECT_ROOT / tree).rglob("*.md"))
    generated = PROJECT_ROOT / GENERATED_TREE
    return [f for f in files if not f.is_relative_to(generated) or f.name == "README.md"]


def prose_lines(text: str) -> list[str]:
    """Lines outside fenced code blocks, with inline code removed."""
    lines, in_fence = [], False
    for line in text.splitlines():
        if FENCE.match(line.strip()):
            in_fence = not in_fence
            continue
        if not in_fence:
            lines.append(INLINE_CODE.sub("", line))
    return lines


def slug(heading: str) -> str:
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading)  # [text](url) -> text
    text = text.replace("`", "").lower()
    kept = "".join(
        c for c in text if c in "-_ " or not unicodedata.category(c).startswith(("P", "S"))
    )
    return kept.replace(" ", "-")


def anchors(path: Path) -> set[str]:
    found: set[str] = set()
    seen: dict[str, int] = {}
    in_fence = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if FENCE.match(line.strip()):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        found.update(HTML_ID.findall(line))
        match = HEADING.match(line)
        if match:
            base = slug(match.group(1))
            count = seen.get(base, 0)
            seen[base] = count + 1
            found.add(base if count == 0 else f"{base}-{count}")
    return found


def broken_links(path: Path) -> list[str]:
    problems = []
    for line in prose_lines(path.read_text(encoding="utf-8")):
        for target in LINK.findall(line):
            if EXTERNAL.match(target):
                continue
            file_part, _, anchor = target.partition("#")
            linked = (path.parent / unquote(file_part)).resolve() if file_part else path
            if not linked.exists():
                problems.append(f"{target}: no such file")
            elif anchor and linked.suffix == ".md" and unquote(anchor) not in anchors(linked):
                problems.append(f"{target}: no heading #{anchor} in {linked.name}")
    return problems


def test_markdown_files_are_found() -> None:
    names = {f.relative_to(PROJECT_ROOT).as_posix() for f in markdown_files()}
    assert {"README.md", "docs/local-llm.md", "agent/docs/architecture.md"} <= names
    assert {"README.th.md", "README.ja.md", "README.vi.md"} <= names


@pytest.mark.parametrize(
    "path", markdown_files(), ids=lambda p: p.relative_to(PROJECT_ROOT).as_posix()
)
def test_relative_links_resolve(path: Path) -> None:
    assert broken_links(path) == []


@pytest.mark.parametrize(
    ("heading", "expected"),
    [
        ("Cheaper model: Haiku 5.5 vs Sonnet 5.5", "cheaper-model-haiku-55-vs-sonnet-55"),
        ("Audio and video (subtitles)", "audio-and-video-subtitles"),
        ("Is a difference real?", "is-a-difference-real"),
        ("1. Start a local model server", "1-start-a-local-model-server"),
        ("Translate with `--domain`", "translate-with---domain"),
        (
            "Japanese and Vietnamese: four more directions",
            "japanese-and-vietnamese-four-more-directions",
        ),
    ],
)
def test_slug_matches_github(heading: str, expected: str) -> None:
    assert slug(heading) == expected
