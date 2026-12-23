"""PAR-238: the owner's review of the Thai translationese pack, entry by entry.

Run from the repository root (offline, no model call):

    uv run python docs/results/2026-12-23-thai-pack-review/review_sheet.py build
    # open runs/thai-pack-review/sheet.html, decide every entry, save decisions.csv
    uv run python docs/results/2026-12-23-thai-pack-review/review_sheet.py check decisions.csv

`build` writes the sheet, one HTML page with keep / fix / drop per entry, into the
git-ignored `runs/thai-pack-review/`, and `entries.json` next to this script: the pack id
the sheet was built from and the id of every entry. Beside a pattern with a regex the sheet
lists what the regex finds in native Thai, and beside a set phrase where the Life Insurance
Act uses it. It is evidence, not advice: the sheet suggests no answer.

`check` refuses a decisions file that misses an entry, repeats one, names an unknown one,
was made from another pack, or asks for a fix without saying what to change. It prints the
counts and every entry that is not a plain keep.
"""

import argparse
import csv
import html
import io
import json
import re
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from parlance.profiles import get_profile
from parlance.profiles.translationese import NativeExample, TranslationesePack, load_pack

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ENTRIES = HERE / "entries.json"
SHEET = ROOT / "runs" / "thai-pack-review" / "sheet.html"
NATIVE_GENERAL = ROOT / "data" / "public" / "th-native-general-v0.1" / "test_set.forward.jsonl"
NATIVE_STATUTE = ROOT / "data" / "public" / "v0.3" / "test_set.tuning.jsonl"
CHOICES = ("keep", "fix", "drop")
COLUMNS = ("entry", "decision", "correction", "note", "pack")
CONTEXT = 35  # characters shown on each side of a match
PHRASE_EXAMPLES = 2


@dataclass(frozen=True)
class Entry:
    """One thing to decide on: its id, the section it is listed in, and what to show."""

    id: str
    section: str
    title: str
    rows: list[tuple[str, str]]  # label, text
    evidence: list[tuple[str, list[str]]]  # summary, matches as HTML


def _jsonl(path: Path) -> list[dict[str, str]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def native_texts() -> dict[str, list[str]]:
    """Native Thai by kind: the general paragraphs, and the Life Insurance Act's wording."""
    general = [item["source"] for item in _jsonl(NATIVE_GENERAL)]
    statute = [i["reference"] for i in _jsonl(NATIVE_STATUTE) if i["target_lang"] == "th"]
    return {"Thai Wikipedia": general, "Life Insurance Act": statute}


def matches(regex: str, texts: Iterable[str]) -> list[str]:
    """Every match of ``regex`` in the normalized ``texts``, marked, with some context."""
    normalize = get_profile("th").normalize
    found = []
    for text in map(normalize, texts):
        for match in re.finditer(regex, text):
            start, end = match.span()
            before = text[max(0, start - CONTEXT) : start]
            after = text[end : end + CONTEXT]
            found.append(
                f"{html.escape(before)}<mark>{html.escape(match.group())}</mark>"
                f"{html.escape(after)}"
            )
    return found


def _phrase_regex(phrase: str) -> str:
    """A set phrase as a regex: "…" is an open slot."""
    parts = [re.escape(part.strip()) for part in phrase.split("…") if part.strip()]
    return ".{1,60}?".join(parts)


def _excerpt(entry_id: str, section: str, title: str, example: NativeExample) -> Entry:
    rows = [
        ("Text", example.text),
        ("Kind of text", example.genre),
        ("Source", example.source),
    ]
    return Entry(entry_id, section, title, rows, [])


def entries(pack: TranslationesePack) -> list[Entry]:
    """Everything in ``pack`` that needs a decision, in the order of the file."""
    native = native_texts()
    result = []
    for pattern in pack.patterns:
        evidence = []
        if pattern.regex:
            for kind, texts in native.items():
                found = matches(pattern.regex, texts)
                summary = f"The counting rule finds {len(found)} in {len(texts)} native texts"
                evidence.append((f"{summary} ({kind})", found))
        rows = [("Avoid", pattern.avoid), ("Prefer", pattern.prefer)]
        if not pattern.regex:
            rows.append(("Counting rule", "none: this pattern is only shown to the model"))
        section = "Patterns and their before/after pairs"
        result.append(Entry(f"pattern:{pattern.id}", section, pattern.id, rows, evidence))
        for number, pair in enumerate(pattern.examples, 1):
            pair_rows = [("Before", pair.before), ("After", pair.after)]
            title = f"{pattern.id}: before/after pair"
            result.append(Entry(f"pair:{pattern.id}:{number}", section, title, pair_rows, []))
    for number, example in enumerate(pack.native_examples, 1):
        section = "Native excerpts: insurance policy wording"
        result.append(_excerpt(f"excerpt:policy:{number}", section, f"Excerpt {number}", example))
    for genre, entry in pack.genres.items():
        name = genre.replace("_", " ")
        section = f"Genre: {name}"
        for number, phrase in enumerate(entry.set_phrases, 1):
            found = matches(_phrase_regex(phrase.phrase), native["Life Insurance Act"])
            summary = f"Used {len(found)} times in {len(native['Life Insurance Act'])} passages"
            shown = [(f"{summary} of the Life Insurance Act", found[:PHRASE_EXAMPLES])]
            rows = [
                ("English", phrase.replaces),
                ("Set phrase", phrase.phrase),
                ("Found in", phrase.found_in),
            ]
            title = f"Set phrase {number}"
            result.append(Entry(f"phrase:{genre}:{number}", section, title, rows, shown))
        if entry.digits is not None:
            rows = [("Write numbers with", entry.digits)]
            title = "Digits"
            result.append(Entry(f"convention:{genre}:digits", section, title, rows, []))
        if entry.list_item_end is not None:
            ending = entry.list_item_end or 'nothing (an English ";" is dropped)'
            rows = [("A list item ends with", ending)]
            title = "End of a list item"
            result.append(Entry(f"convention:{genre}:list_item_end", section, title, rows, []))
        for number, example in enumerate(entry.native_examples, 1):
            entry_id = f"excerpt:{genre}:{number}"
            result.append(_excerpt(entry_id, section, f"Excerpt {number}", example))
    return result


def _entry_html(entry: Entry) -> str:
    esc = html.escape
    rows = "".join(f"<dt>{esc(label)}</dt><dd>{esc(text)}</dd>" for label, text in entry.rows)
    evidence = ""
    for summary, found in entry.evidence:
        if found:
            items = "".join(f"<li>{match}</li>" for match in found)
            evidence += f"<details><summary>{esc(summary)}</summary><ul>{items}</ul></details>"
        else:
            evidence += f'<p class="none">{esc(summary)}</p>'
    choices = "".join(
        f'<label><input type="radio" name="{esc(entry.id)}" value="{choice}">'
        f"<span>{choice.capitalize()}</span></label>"
        for choice in CHOICES
    )
    return (
        f'<article data-entry="{esc(entry.id)}"><h3>{esc(entry.title)}</h3><dl>{rows}</dl>'
        f'{evidence}<fieldset><legend class="hidden">Decision</legend>{choices}</fieldset>'
        '<label class="text correction">Corrected text'
        '<textarea data-field="correction" rows="2"></textarea></label>'
        '<label class="text">Note (optional)'
        '<textarea data-field="note" rows="1"></textarea></label></article>'
    )


def render(pack: TranslationesePack, listed: Sequence[Entry]) -> str:
    """The review sheet: one page that needs no server and no network."""
    body, section = [], ""
    for entry in listed:
        if entry.section != section:
            section = entry.section
            body.append(f"<h2>{html.escape(section)}</h2>")
        body.append(_entry_html(entry))
    template = (HERE / "sheet_template.html").read_text(encoding="utf-8")
    return template.replace("__PACK__", pack.pack_id).replace("__ENTRIES__", "\n".join(body))


def build() -> None:
    """Write the sheet and the list of its entries."""
    pack = load_pack("th")
    if pack is None:
        sys.exit("no Thai pack is shipped")
    if pack.review.status != "unreviewed":
        sys.exit(f"{pack.pack_id} is already {pack.review.status}: nothing to review")
    listed = entries(pack)
    SHEET.parent.mkdir(parents=True, exist_ok=True)
    SHEET.write_text(render(pack, listed), encoding="utf-8", newline="\n")
    record = {"pack": pack.pack_id, "entries": [entry.id for entry in listed]}
    ENTRIES.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(listed)} entries of {pack.pack_id} -> {SHEET}")


def problems(rows: Sequence[dict[str, str]], pack_id: str, expected: Sequence[str]) -> list[str]:
    """Why ``rows`` cannot be applied; empty when every entry has one usable decision."""
    found = []
    seen = Counter(row["entry"] for row in rows)
    found += [f"{entry}: no decision" for entry in expected if entry not in seen]
    found += [f"{entry}: not in the sheet" for entry in seen if entry not in expected]
    found += [f"{entry}: decided {count} times" for entry, count in seen.items() if count > 1]
    for row in rows:
        if row["pack"] != pack_id:
            found.append(f"{row['entry']}: made from {row['pack']}, not {pack_id}")
        if row["decision"] not in CHOICES:
            found.append(f"{row['entry']}: decision {row['decision']!r}")
        elif row["decision"] == "fix" and not (row["correction"].strip() or row["note"].strip()):
            found.append(f"{row['entry']}: fix, but no correction or note")
    return found


def check(path: Path) -> None:
    """Refuse an incomplete decisions file; print the counts and what is to change."""
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if tuple(reader.fieldnames or ()) != COLUMNS:
            sys.exit(f"{path}: columns must be {', '.join(COLUMNS)}")
        rows = list(reader)
    record = json.loads(ENTRIES.read_text(encoding="utf-8"))
    if found := problems(rows, record["pack"], record["entries"]):
        sys.exit("\n".join([f"{path}: {len(found)} problems", *found]))
    counts = Counter(row["decision"] for row in rows)
    print(f"{len(rows)} decisions: " + ", ".join(f"{counts[c]} {c}" for c in CHOICES))
    for row in rows:
        if row["decision"] != "keep" or row["note"].strip():
            print(f"- {row['entry']}: {row['decision']}")
            for field in ("correction", "note"):
                if row[field].strip():
                    print(f"    {field}: {row[field].strip()}")


def main() -> None:
    parser = argparse.ArgumentParser(description="PAR-238: review of the Thai pack")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("build", help="write the review sheet")
    commands.add_parser("check", help="check a decisions file").add_argument("path", type=Path)
    arguments = parser.parse_args()
    if isinstance(sys.stdout, io.TextIOWrapper):  # Thai on a Windows console
        sys.stdout.reconfigure(encoding="utf-8")
    if arguments.command == "build":
        build()
    else:
        check(arguments.path)


if __name__ == "__main__":
    main()
