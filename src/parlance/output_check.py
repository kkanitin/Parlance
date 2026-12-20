"""Flag model output that is probably not just a translation (PAR-94).

A model may add an explanation, repeat itself or invent content. chrF and term
accuracy can miss that: the 2026-11-08 smoke test had an output that reversed
"insurer" and "insured" and appended a markdown explanation, yet scored 3/3
terms. Two cheap checks catch the visible part of the problem:

- **Too long.** The output is much longer than the source would need in the
  target language. Each profile's `relative_length` gives the expected length;
  the slack keeps short items such as "(3) reinsurance;" from being flagged.
- **Markdown the source does not have.** Headings, bold, bullets or separator
  lines, which a translation of plain text should not contain.

Thresholds were set on the public v0.2 run (3,732 outputs): they flag 5
qwen3:8b outputs, all wrong (repeated sentences, invented content), and no
cloud output or reference translation. A ratio of 1.6 starts to flag good
cloud translations of short items.
The warnings only flag outputs for review. They never change the text.
"""

import re

from parlance.profiles import LanguageProfile

OVERLONG_OUTPUT_WARNING = "output much longer than the source"
MARKDOWN_OUTPUT_WARNING = "output has markdown the source does not have"
# Either warning; the eval summary counts outputs with any of them as "Extra text".
EXTRA_TEXT_WARNINGS = (OVERLONG_OUTPUT_WARNING, MARKDOWN_OUTPUT_WARNING)

# Flag an output longer than MAX_LENGTH_RATIO x the expected length + LENGTH_SLACK characters.
MAX_LENGTH_RATIO = 1.7
LENGTH_SLACK = 20

_MARKDOWN = (
    re.compile(r"^\s{0,3}#{1,6}\s", re.MULTILINE),  # heading
    re.compile(r"\*\*[^*\n]+\*\*"),  # bold
    re.compile(r"^\s*[-*+]\s+\S", re.MULTILINE),  # bullet
    re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$", re.MULTILINE),  # separator line
)


def expected_length(source: str, source_profile: LanguageProfile, target: LanguageProfile) -> float:
    """Characters a translation of ``source`` usually needs in the target language."""
    return len(source) * target.relative_length / source_profile.relative_length


def check_output(
    source: str,
    output: str,
    source_profile: LanguageProfile,
    target: LanguageProfile,
    raw_output: str | None = None,
) -> list[str]:
    """Warnings for ``output`` as a translation of ``source`` (empty when it looks normal).

    ``raw_output`` is the model's answer before the segments were reassembled; markdown
    is looked for there, because reassembling flattens the line breaks headings need.
    """
    warnings = []
    limit = MAX_LENGTH_RATIO * expected_length(source, source_profile, target) + LENGTH_SLACK
    if len(output.strip()) > limit:
        warnings.append(OVERLONG_OUTPUT_WARNING)
    answer = output if raw_output is None else raw_output
    if any(p.search(answer) and not p.search(source) for p in _MARKDOWN):
        warnings.append(MARKDOWN_OUTPUT_WARNING)
    return warnings
