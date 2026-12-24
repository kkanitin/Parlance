"""Translationese pattern rate (PAR-219; deferred from PAR-218): pack hits per 1,000 words.

For each direction whose target language has a translationese pack
(`profiles.translationese`), the pack's counted patterns (those with a regex) are matched on
both sides' texts, A and B, and the hits are divided by the items' English-side words (the
source of en→x, the reference of x→en: `scorecard.english_words`, as the MQM rates of
PAR-198), times 1,000. Only items where both sides have a text count (empty or blank text is
none, as in `needs_judging`), so A and B are measured on the same words. A direction with no
pack, or no English side, gets no rate.

It is a rough proxy, offline and free: a regex sees a word, not whether a native writer would
have used it there (native text also has some), and patterns no regex can see (a pronoun that
should have been dropped) are not counted. Use it next to the pairwise judge, never alone.
Ids, counts and rates only are written (`naturalness/patterns/`), never the texts.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path

from pydantic import BaseModel

from parlance.eval.dataset import EvalItem
from parlance.eval.naturalness import FOLDER_NAME, PairedItem
from parlance.eval.scorecard import english_words
from parlance.profiles import get_profile
from parlance.profiles.translationese import load_pack, pattern_counts

PER_WORDS = 1000
SUBFOLDER = "patterns"  # under naturalness/, so `load_reports` (naturalness/*.json) skips it


class PatternRate(BaseModel):
    """One direction's pattern hits on A and on B, per 1,000 English-side words."""

    pair: str
    pack: str  # the pack's id, e.g. th.v1@1a2b3c4d
    pack_status: str  # unreviewed, self-reviewed or reviewed
    items: int  # items with a text on both sides
    english_words: int
    hits_a: int
    hits_b: int
    rate_a: float | None = None  # None without English-side words
    rate_b: float | None = None
    by_pattern_a: dict[str, int]
    by_pattern_b: dict[str, int]


def pattern_rates(paired: Sequence[PairedItem], items: Mapping[str, EvalItem]) -> list[PatternRate]:
    """One rate per direction (sorted) whose target language has a pack."""
    rates = []
    for pair in sorted({p.pair for p in paired}):
        in_pair = [p for p in paired if p.pair == pair and _has_both_texts(p)]
        if not in_pair:
            continue
        target = get_profile(in_pair[0].direction.target_lang)
        pack = load_pack(target.code)
        if pack is None:
            continue
        words = sum(english_words(items[p.item_id]) for p in in_pair)
        counts_a: Counter[str] = Counter()
        counts_b: Counter[str] = Counter()
        for p in in_pair:
            counts_a.update(pattern_counts(pack, target, p.a or ""))
            counts_b.update(pattern_counts(pack, target, p.b or ""))
        hits_a, hits_b = sum(counts_a.values()), sum(counts_b.values())
        rates.append(
            PatternRate(
                pair=pair,
                pack=pack.pack_id,
                pack_status=pack.review.status,
                items=len(in_pair),
                english_words=words,
                hits_a=hits_a,
                hits_b=hits_b,
                rate_a=PER_WORDS * hits_a / words if words else None,
                rate_b=PER_WORDS * hits_b / words if words else None,
                by_pattern_a=dict(sorted(counts_a.items())),
                by_pattern_b=dict(sorted(counts_b.items())),
            )
        )
    return rates


def _has_both_texts(item: PairedItem) -> bool:
    """Both sides have text; empty or blank counts as none, as in `needs_judging`."""
    return bool((item.a or "").strip() and (item.b or "").strip())


def render_rates(rates: Sequence[PatternRate]) -> list[str]:
    """Markdown lines; none when no direction has a pack."""
    if not rates:
        return []
    lines = [
        "",
        "### Translationese pattern rate",
        "",
        f"Pack pattern hits per {PER_WORDS:,} English-side words (regex, a rough proxy; "
        "lower reads less translated). An unreviewed pack has not been checked by a native "
        "speaker; a self-reviewed one was checked by one who works on the project, not by an "
        "independent one.",
        "",
        "| Pair | Pack | Items | English words | A per 1,000 | B per 1,000 |",
        "|---|---|---|---|---|---|",
    ]
    lines.extend(
        f"| {r.pair} | {r.pack} ({r.pack_status}) | {r.items} | {r.english_words} "
        f"| {_rate(r.rate_a, r.hits_a)} | {_rate(r.rate_b, r.hits_b)} |"
        for r in rates
    )
    return lines


def _rate(rate: float | None, hits: int) -> str:
    return f"– ({hits} hits)" if rate is None else f"{rate:.1f} ({hits})"


def write_rates(run_dir: Path, stem: str, rates: Sequence[PatternRate]) -> Path | None:
    """Write the rates next to the naturalness report (same ``stem``); None when empty."""
    if not rates:
        return None
    folder = run_dir / FOLDER_NAME / SUBFOLDER
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{stem}.json"
    body = "[\n" + ",\n".join(r.model_dump_json(indent=2) for r in rates) + "\n]\n"
    path.write_text(body, encoding="utf-8")
    return path
