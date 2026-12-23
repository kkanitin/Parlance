"""L1 format gate (PAR-223): markup, placeholders, links, tables and code survive.

A formatting leak is the most visible sign of a raw machine-translated paste. Like the
other L1 gates it is deterministic and any failure is critical. Compared between source
and translation:

- **placeholders** exactly, as a multiset: ``{name}``, ``{0}``, ``{{var}}``, printf
  ``%s`` / ``%1$s`` / ``%(name)s`` (no space flag, so "10% discount" is not one) and ICU
  arguments (``{count, plural, ...}``: the argument name and type; the messages inside
  are translatable);
- **tags**: HTML/XML tag names as a multiset (open, close and self-closing), and a
  translation must be balanced when its source is;
- **emphasis**: Markdown ``**``, ``__`` and ``~~`` markers, counted;
- **code**: code spans and fenced code blocks byte for byte;
- **links**: URLs of Markdown links, autolinks, bare URLs and ``href``/``src``
  attributes as a multiset; the link text may be translated;
- **tables**: Markdown table rows and their column counts, so a table flattened into
  running text fails.

Inline features are compared per scoring unit and for the document; as for facts, a unit
difference counts only if the document has it too (the feature may have moved to the
next sentence). Fences and tables span sentences, so they are compared for the document
only. Plain text has none of these and passes trivially. Not in this gate: untranslated
fragments and non-native punctuation, which need language judgement (the L4 critic's
locale and translationese categories, PAR-194). Language-neutral (ADR 0004).
"""

import re
from collections import Counter

from parlance.scoring.models import GateEvidence

Feature = tuple[str, str]  # (kind, value)

_FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})[^\n]*\n.*?^[ \t]*\1[ \t]*$", re.MULTILINE | re.DOTALL)
_CODE_SPAN = re.compile(r"(`+)(?!`)(.+?)(?<!`)\1(?!`)")
_MARKDOWN_LINK = re.compile(
    r"!?\[(?:[^\[\]]|\[[^\[\]]*\])*\]\(\s*<?([^()\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)"
)
_AUTOLINK = re.compile(r"<((?:https?|mailto):[^>\s]+)>")
_ATTRIBUTE_URL = re.compile(r"\b(?:href|src)\s*=\s*[\"']([^\"']+)[\"']", re.IGNORECASE)
_BARE_URL = re.compile(r"https?://[^\s<>()\"']+[^\s<>().,;:!?'\"]")
_TAG = re.compile(r"<(/?)([A-Za-z][\w:-]*)\b[^<>]*?(/?)>")
_PLACEHOLDERS = (
    re.compile(r"\{\{\s*[\w.-]+\s*\}\}"),  # {{var}}
    re.compile(r"(?<!\{)\{(?:[A-Za-z_][\w.]*|\d+)\}(?!\})"),  # {name}, {0}
    re.compile(r"%(?:\d+\$)?[-+0#]*\d*(?:\.\d+)?[sdifuxXeEgGc@](?![A-Za-z])"),  # %s, %1$d
    re.compile(r"%\([A-Za-z_]\w*\)[sdifr]"),  # %(name)s
)
_ICU_ARGUMENT = re.compile(
    r"\{\s*([A-Za-z_]\w*)\s*,\s*(plural|selectordinal|select|number|date|time)\b"
)
_ICU_EXACT = re.compile(r"=\d+(?=\s*\{)")  # the "=1" of an ICU plural branch
_ENTITY = re.compile(r"&(?:#\d+|#x[0-9a-f]+|[a-z][a-z0-9]*);", re.IGNORECASE)
_EMPHASIS = re.compile(r"\*\*|__|~~")
_TABLE_ROW = re.compile(r"^[ \t]*\|.*\|[ \t]*$", re.MULTILINE)
_CELL_SPLIT = re.compile(r"(?<!\\)\|")


def fences(text: str) -> list[str]:
    """Fenced code blocks, as written."""
    return [match.group(0).strip() for match in _FENCE.finditer(text)]


def table_shapes(text: str) -> list[list[int]]:
    """Each Markdown table's column count per row, in order."""
    tables: list[list[int]] = []
    previous_end = -2
    for match in _TABLE_ROW.finditer(text):
        row = match.group(0).strip()
        cells = len(_CELL_SPLIT.split(row.strip("|")))
        if match.start() == previous_end + 1 and tables:
            tables[-1].append(cells)
        else:
            tables.append([cells])
        previous_end = match.end()
    return tables


def inline_features(text: str) -> Counter[Feature]:
    """Placeholders, tags, emphasis, code spans and URLs in ``text`` (fences removed)."""
    rest = _FENCE.sub(" ", text)
    found: Counter[Feature] = Counter()
    for match in _CODE_SPAN.finditer(rest):
        found["code span", match.group(2)] += 1
    rest = _CODE_SPAN.sub(" ", rest)
    for match in _MARKDOWN_LINK.finditer(rest):
        found["link", match.group(1)] += 1
    rest = _MARKDOWN_LINK.sub(" ", rest)
    for pattern in (_AUTOLINK, _ATTRIBUTE_URL):
        for match in pattern.finditer(rest):
            found["link", match.group(1)] += 1
        rest = pattern.sub(" ", rest) if pattern is _AUTOLINK else rest
    for match in _TAG.finditer(rest):
        closing, name, self_closing = match.groups()
        kind = "close" if closing else "self-closing" if self_closing else "open"
        found["tag", f"{kind} {name.lower()}"] += 1
    rest = _ATTRIBUTE_URL.sub(" ", _TAG.sub(" ", rest))
    for match in _BARE_URL.finditer(rest):
        found["link", match.group(0)] += 1
    rest = _BARE_URL.sub(" ", rest)
    for match in _ICU_ARGUMENT.finditer(rest):
        found["placeholder", f"{{{match.group(1)}, {match.group(2)}}}"] += 1
    for pattern in _PLACEHOLDERS:
        for match in pattern.finditer(rest):
            found["placeholder", match.group(0)] += 1
    for match in _EMPHASIS.finditer(rest):
        found["emphasis", match.group(0)] += 1
    return found


def protected_spans(text: str) -> list[tuple[int, int]]:
    """(start, end) of the markup in ``text`` that a formatting rule must not touch (PAR-236).

    Code, tags, URLs (not a link's text), placeholders and character entities; spans may
    overlap.
    """
    whole = (_FENCE, _CODE_SPAN, _AUTOLINK, _TAG, _ATTRIBUTE_URL, _BARE_URL)
    placeholders = (*_PLACEHOLDERS, _ICU_ARGUMENT, _ICU_EXACT, _ENTITY)
    spans = [m.span() for pattern in (*whole, *placeholders) for m in pattern.finditer(text)]
    return spans + [m.span(1) for m in _MARKDOWN_LINK.finditer(text)]


def balanced(text: str) -> bool:
    """Whether the HTML/XML tags of ``text`` close in order (void tags excepted)."""
    stack: list[str] = []
    for match in _TAG.finditer(_CODE_SPAN.sub(" ", _FENCE.sub(" ", text))):
        closing, name, self_closing = match.groups()
        name = name.lower()
        if self_closing or name in _VOID_TAGS:
            continue
        if not closing:
            stack.append(name)
        elif not stack or stack.pop() != name:
            return False
    return not stack


_VOID_TAGS = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source",
     "track", "wbr"}
)  # fmt: skip


def compare_inline(source: str, target: str) -> list[tuple[str, Feature]]:
    """(missing | extra, feature) for each inline feature the two texts do not share."""
    source_features, target_features = inline_features(source), inline_features(target)
    differences = [("missing", f) for f in (source_features - target_features).elements()]
    differences += [("extra", f) for f in (target_features - source_features).elements()]
    return differences


def format_evidence(
    source_text: str, target_text: str, units: list[tuple[str, str]]
) -> list[GateEvidence]:
    """Evidence of the format gate for a document and its units' (source, target) texts."""
    document = compare_inline(source_text, target_text)
    in_document = Counter(document)
    shown: Counter[tuple[str, Feature]] = Counter()
    evidence = []
    for number, (source, target) in enumerate(units):
        if not target:
            continue  # an omitted unit is the omission gate's business
        for difference in compare_inline(source, target):
            if shown[difference] >= in_document[difference]:
                continue  # moved to a neighbouring unit
            shown[difference] += 1
            evidence.append(_evidence(difference, number))
    left = in_document - shown
    evidence.extend(_evidence(difference, None) for difference in left.elements())
    if balanced(source_text) and not balanced(target_text):
        evidence.append(GateEvidence(kind="unbalanced tags", segment_index=None))
    source_fences, target_fences = Counter(fences(source_text)), Counter(fences(target_text))
    evidence.extend(
        GateEvidence(kind="changed code block", segment_index=None, text=block)
        for block in (source_fences - target_fences).elements()
    )
    if table_shapes(source_text) != table_shapes(target_text):
        evidence.append(GateEvidence(kind="table structure", segment_index=None))
    return evidence


def _evidence(difference: tuple[str, Feature], segment_index: int | None) -> GateEvidence:
    side, (kind, value) = difference
    return GateEvidence(kind=f"{side} {kind}", segment_index=segment_index, text=value)
