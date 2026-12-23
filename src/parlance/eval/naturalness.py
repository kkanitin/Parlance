"""Pairwise naturalness judge (PAR-218, epic PAR-217): which of two texts reads more native?

COMET and chrF do not see translationese, and the MQM critic flags it only as minor
errors, so naturalness gets its own measure. For each item, a judge model gets the source
and two target texts, A and B (two runs' outputs, or a run's output and the dataset
reference), and answers which reads more like text written natively in the target language
for the given genre, or a tie (`prompts/naturalness.v1.md`). The source is shown only so
the judge can say whether either text changed the meaning; that is reported apart and does
not decide the preference.

Language-neutral by construction: the prompt names no language (a unit test checks it);
the target language, locale and genre come in as placeholders.

Noise rules, as PAR-198's:

- The order the two texts are shown in is drawn per item and repeat from a seed, so a
  judge that favours the first (or second) text cancels out; how often the text shown
  first won is reported as **position bias**.
- Each item is judged ``repeats`` times (default 3). Its score is B's share of the judged
  repeats: a win 1, a tie 0.5, a loss 0. Run level, B's **win rate** is the mean over
  items (0-100), with a bootstrap interval over items and a randomization p-value against
  "no preference" (`eval/significance.py`, as `run_compare` uses). The **tie share** is
  reported next to it.
- Identical texts are a tie without a model call.
- **Layout.** With ``layout="flattened"`` every text (both sides and the source) has its
  line breaks and runs of spaces collapsed to single spaces before judging, so a judge
  that can only tell lineated text from a prose paragraph cannot win: it must read the
  wording. Use it as a control whenever the two sides are laid out differently (lyrics,
  verse, lists).

Only ids, counts and scores are written (`naturalness/*.json(l)` in B's run folder), never
the texts or the judge's reasons: a reason can quote the text.
"""

import hashlib
import json
import random
import re
import statistics
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ValidationError

from parlance.eval.runner import DEFAULT_BACKOFF, RateLimitBackoff
from parlance.eval.significance import (
    SignificanceConfig,
    Stats,
    randomization_p_value,
    score_interval,
)
from parlance.models import Usage
from parlance.profiles import get_profile
from parlance.prompt_template import PromptTemplate
from parlance.translators.base import ChatModel, is_rate_limit

TEMPLATE_NAME = "naturalness"
DEFAULT_VERSION = "v1"
DEFAULT_REPEATS = 3
FOLDER_NAME = "naturalness"
REFERENCE = "reference"  # the side that is the dataset's reference, not a run's output
NOT_TRANSLATED = "not translated"
JUDGE_FAILED = "judge failed"

Verdict = Literal["a", "b", "none"]  # which side reads more native, beyond the interval
Layout = Literal["kept", "flattened"]


class JudgeAnswer(BaseModel):
    """The judge's answer as the prompt asks for it ("1" = the text shown first)."""

    more_native: Literal["1", "2", "tie"]
    meaning_changed: Literal["none", "1", "2", "both"]


_OBJECT = re.compile(r"\{.*\}", re.DOTALL)


def parse_answer(text: str) -> JudgeAnswer | None:
    """The JSON object in ``text``; None if there is none or it does not fit the form."""
    match = _OBJECT.search(text)
    if match is None:
        return None
    try:
        return JudgeAnswer.model_validate(json.loads(match.group(0)))
    except (ValueError, ValidationError):
        return None


@dataclass(frozen=True)
class Judgement:
    """One judge call: its answer (None if unusable), the model and the usage."""

    answer: JudgeAnswer | None
    model: str
    usage: Usage


@dataclass(frozen=True)
class Direction:
    """What the judge is told about one item: languages, locales and genre."""

    source_lang: str
    target_lang: str
    source_locale: str
    target_locale: str
    genre: str


class NaturalnessJudge:
    """A chat model and the versioned naturalness prompt."""

    def __init__(
        self, chat: ChatModel, prompts_dir: Traversable, version: str = DEFAULT_VERSION
    ) -> None:
        self._chat = chat
        self._template = PromptTemplate(prompts_dir / f"{TEMPLATE_NAME}.{version}.md")
        self.model = chat.name

    @property
    def template_id(self) -> str:
        return self._template.template_id

    def judge(self, source: str, first: str, second: str, direction: Direction) -> Judgement:
        names = {
            "source_name": get_profile(direction.source_lang).name,
            "target_name": get_profile(direction.target_lang).name,
            "source_locale": direction.source_locale,
            "target_locale": direction.target_locale,
            "genre": direction.genre,
        }
        system = self._template.render("system", **names)
        user = self._template.render(
            "user", source=source.strip(), first=first.strip(), second=second.strip(), **names
        )
        completion = self._chat.complete(system, user)
        return Judgement(parse_answer(completion.text), completion.model, completion.usage)


@dataclass(frozen=True)
class PairedItem:
    """One item to judge: its source and the two texts (None = that side has no text)."""

    item_id: str
    pair: str
    source: str
    a: str | None
    b: str | None
    direction: Direction


class ItemNaturalness(BaseModel):
    """One item's judgements, counted; no text. Repeats count once each."""

    item_id: str
    pair: str
    repeats: int
    judged: int = 0  # repeats with a usable answer
    b_wins: int = 0
    a_wins: int = 0
    ties: int = 0
    first_preferred: int = 0  # non-tie answers that chose the text shown first
    meaning_changed_a: int = 0  # answers saying A changed the meaning
    meaning_changed_b: int = 0
    unparsed: int = 0  # answers not in the asked form
    failed_repeats: int = 0  # calls that raised
    cost_usd: float | None = None
    reason: str | None = None  # why nothing was judged (text-free)

    @property
    def score(self) -> float | None:
        """B's share of the judged repeats (a tie counts half); None if none was judged."""
        if not self.judged:
            return None
        return (self.b_wins + 0.5 * self.ties) / self.judged


def needs_judging(item: PairedItem) -> bool:
    """Whether judging ``item`` takes model calls: both sides have text, and they differ.

    Empty or blank text counts as no text: a forward round-trip item's reference is ``""``
    by design, and comparing a text with nothing would be a paid, meaningless call.
    """
    a, b = (item.a or "").strip(), (item.b or "").strip()
    return bool(a and b) and a != b


def flatten(text: str) -> str:
    """Line breaks and runs of whitespace as single spaces."""
    return " ".join(text.split())


def flattened(item: PairedItem) -> PairedItem:
    """``item`` with its source and both texts on one line each."""
    return PairedItem(
        item_id=item.item_id,
        pair=item.pair,
        source=flatten(item.source),
        a=None if item.a is None else flatten(item.a),
        b=None if item.b is None else flatten(item.b),
        direction=item.direction,
    )


def b_shown_first(seed: int, item_id: str, repeat: int) -> bool:
    """Whether B is shown first in this repeat: a fair coin per (seed, item, repeat)."""
    rng = random.Random(f"{seed}:{item_id}:{repeat}")  # noqa: S311 - seeded order; not security
    return rng.random() < 0.5


def failure_reason(exc: BaseException) -> str:
    """Why a judge call failed, without its message: it can quote the text."""
    status = getattr(exc, "status_code", None) or getattr(exc.__cause__, "status_code", None)
    return f"{JUDGE_FAILED}: {type(exc).__name__}" + (f" (HTTP {status})" if status else "")


def _judge_with_retries(
    judge: NaturalnessJudge,
    item: PairedItem,
    texts: tuple[str, str],
    *,
    backoff: RateLimitBackoff,
    sleep: Callable[[float], None],
) -> Judgement:
    retries = 0
    while True:
        try:
            return judge.judge(item.source, *texts, item.direction)
        except Exception as exc:
            if not is_rate_limit(exc) or retries >= backoff.max_retries:
                raise
            sleep(backoff.delay(retries))
            retries += 1


def judge_item(
    judge: NaturalnessJudge,
    item: PairedItem,
    *,
    repeats: int = DEFAULT_REPEATS,
    seed: int,
    backoff: RateLimitBackoff = DEFAULT_BACKOFF,
    sleep: Callable[[float], None] = time.sleep,
) -> ItemNaturalness:
    """Judge one item ``repeats`` times, shuffling which text is shown first."""
    row = ItemNaturalness(item_id=item.item_id, pair=item.pair, repeats=repeats)
    if item.a is None or item.b is None or not item.a.strip() or not item.b.strip():
        return row.model_copy(update={"reason": NOT_TRANSLATED})
    if item.a.strip() == item.b.strip():
        return row.model_copy(update={"judged": repeats, "ties": repeats})
    costs: list[float] = []
    priced = True
    last_failure: Exception | None = None
    for repeat in range(repeats):
        b_first = b_shown_first(seed, item.item_id, repeat)
        texts = (item.b, item.a) if b_first else (item.a, item.b)
        try:
            judgement = _judge_with_retries(judge, item, texts, backoff=backoff, sleep=sleep)
        except Exception as exc:  # kept per repeat: the other repeats are paid
            row.failed_repeats += 1
            last_failure = exc
            continue
        if judgement.usage.cost_usd is None:
            priced = False
        else:
            costs.append(judgement.usage.cost_usd)
        answer = judgement.answer
        if answer is None:
            row.unparsed += 1
            continue
        row.judged += 1
        shown = {"1": "b" if b_first else "a", "2": "a" if b_first else "b"}
        if answer.more_native == "tie":
            row.ties += 1
        else:
            winner = shown[answer.more_native]
            row.b_wins += winner == "b"
            row.a_wins += winner == "a"
            row.first_preferred += answer.more_native == "1"
        changed = {"1", "2"} if answer.meaning_changed == "both" else {answer.meaning_changed}
        row.meaning_changed_a += any(shown.get(c) == "a" for c in changed)
        row.meaning_changed_b += any(shown.get(c) == "b" for c in changed)
    row.cost_usd = sum(costs) if priced else None  # None if any call had no price
    if not row.judged:
        row.reason = failure_reason(last_failure) if last_failure else "judge answer unusable"
    return row


def judge_items(
    judge: NaturalnessJudge,
    items: Sequence[PairedItem],
    *,
    repeats: int = DEFAULT_REPEATS,
    seed: int,
    concurrency: int = 1,
    backoff: RateLimitBackoff = DEFAULT_BACKOFF,
    sleep: Callable[[float], None] = time.sleep,
    on_progress: Callable[[ItemNaturalness], None] | None = None,
) -> list[ItemNaturalness]:
    """`judge_item` over ``items``, in their order."""
    if repeats < 1:
        raise ValueError(f"repeats must be at least 1, got {repeats}")
    lock = threading.Lock()

    def one(item: PairedItem) -> ItemNaturalness:
        row = judge_item(judge, item, repeats=repeats, seed=seed, backoff=backoff, sleep=sleep)
        if on_progress is not None:
            with lock:
                on_progress(row)
        return row

    if concurrency <= 1:
        return [one(item) for item in items]
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        return list(pool.map(one, items))


class NaturalnessSummary(BaseModel):
    """One direction: how often B read more native than A."""

    pair: str
    items: int
    judged: int  # items with at least one judged repeat
    b_win_rate: float | None = None  # 0-100, ties half
    ci_low: float | None = None
    ci_high: float | None = None
    p_value: float | None = None  # against "no preference" (50)
    verdict: Verdict = "none"
    tie_share: float | None = None  # % of judged repeats
    first_preferred_share: float | None = None  # % of non-tie answers: position bias
    meaning_changed_a: float | None = None  # % of judged items, flagged in half the repeats
    meaning_changed_b: float | None = None
    unparsed: int = 0
    failed_repeats: int = 0
    cost_usd: float | None = None


def _percent(part: float, whole: float) -> float | None:
    return 100 * part / whole if whole else None


def _flagged(count: int, judged: int) -> bool:
    return judged > 0 and count / judged >= 0.5


def _rate(summed: Stats) -> float:
    return 100 * float(summed[0]) / float(summed[1])


def summarize(
    rows: Sequence[ItemNaturalness], config: SignificanceConfig | None = None
) -> list[NaturalnessSummary]:
    """One summary per direction, never averaged across directions."""
    config = config or SignificanceConfig()
    summaries = []
    for pair in sorted({r.pair for r in rows}):
        in_pair = [r for r in rows if r.pair == pair]
        judged = [r for r in in_pair if r.score is not None]
        repeats_judged = sum(r.judged for r in judged)
        decided = sum(r.a_wins + r.b_wins for r in judged)
        costs = [r.cost_usd for r in in_pair if r.cost_usd is not None]
        summary = NaturalnessSummary(
            pair=pair,
            items=len(in_pair),
            judged=len(judged),
            tie_share=_percent(sum(r.ties for r in judged), repeats_judged),
            first_preferred_share=_percent(sum(r.first_preferred for r in judged), decided),
            meaning_changed_a=_percent(
                sum(_flagged(r.meaning_changed_a, r.judged) for r in judged), len(judged)
            ),
            meaning_changed_b=_percent(
                sum(_flagged(r.meaning_changed_b, r.judged) for r in judged), len(judged)
            ),
            unparsed=sum(r.unparsed for r in in_pair),
            failed_repeats=sum(r.failed_repeats for r in in_pair),
            cost_usd=sum(costs) if costs else None,
        )
        if judged:
            scores = [float(r.score) for r in judged if r.score is not None]
            stats_b = np.asarray([(s, 1.0) for s in scores], dtype=np.float64)
            stats_a = np.asarray([(1.0 - s, 1.0) for s in scores], dtype=np.float64)

            low, high = score_interval(stats_b, _rate, config)
            win_rate = 100 * statistics.fmean(scores)
            # Swapping A and B per item is "no preference": B's and A's win rates trade
            # places, so the test is the paired randomization test of `run_compare` on B's
            # and A's per-item shares.
            p_value = randomization_p_value(stats_b, stats_a, _rate, config)
            # The percentile interval collapses to a point when every item scores the same,
            # so it alone would call one item a verdict; the test must also pass (it cannot
            # below 6 items at alpha 0.05).
            verdict: Verdict = "none"
            if p_value < config.alpha:
                verdict = "b" if low > 50 else "a" if high < 50 else "none"
            summary = summary.model_copy(
                update={
                    "b_win_rate": win_rate,
                    "ci_low": low,
                    "ci_high": high,
                    "p_value": p_value,
                    "verdict": verdict,
                }
            )
        summaries.append(summary)
    return summaries


class SideSpec(BaseModel):
    """One side of a comparison: a run's variant, or the dataset reference."""

    run_id: str | None = None  # None = the reference
    variant: str | None = None

    @property
    def label(self) -> str:
        return REFERENCE if self.run_id is None else f"{self.run_id}:{self.variant}"


class NaturalnessReport(BaseModel):
    """What `naturalness/<name>.json` holds: the settings and one summary per direction."""

    a: SideSpec
    b: SideSpec
    dataset_sha256: str
    genre: str
    layout: Layout = "kept"
    pair: str | None = None  # the one direction judged (--pair); None = every direction
    judge_model: str
    judge_template: str
    repeats: int
    seed: int
    significance: dict[str, Any]
    created_at: datetime
    summaries: list[NaturalnessSummary]


# Longer stems are cut (`report_name`): a file name holds 255 characters, ".jsonl" included,
# and two variants with every feature named pass that.
MAX_STEM_LENGTH = 249


def report_name(
    b_variant: str,
    a: SideSpec,
    layout: Layout = "kept",
    pair: str | None = None,
    version: str = DEFAULT_VERSION,
) -> str:
    """The file stem: B's variant against A (then the layout, if flattened, the pair, if
    only one was judged, and the prompt version, if not the default, so that it does not
    replace the default's paid report), with characters a path cannot hold replaced.

    A stem over `MAX_STEM_LENGTH` is cut and ends in a hash of the whole, so two long names
    that start alike stay apart; the report itself holds both variants in full."""
    against = REFERENCE if a.run_id is None else f"{a.run_id}-{a.variant}"
    stem = re.sub(r"[^A-Za-z0-9.+=-]+", "-", b_variant).strip("-")
    stem += "__vs__" + re.sub(r"[^A-Za-z0-9.+=-]+", "-", against).strip("-")
    stem += "__flattened" if layout == "flattened" else ""
    stem += "" if pair is None else "__" + re.sub(r"[^A-Za-z0-9]+", "-", pair)
    if version != DEFAULT_VERSION:
        stem += "__" + re.sub(r"[^A-Za-z0-9.+=-]+", "-", version)
    if len(stem) <= MAX_STEM_LENGTH:
        return stem
    digest = hashlib.sha256(stem.encode()).hexdigest()[:12]
    return f"{stem[: MAX_STEM_LENGTH - len(digest) - 2]}__{digest}"


def check_writable(
    run_dir: Path,
    b_variant: str,
    a: SideSpec,
    layout: Layout,
    *,
    pair: str | None = None,
    version: str = DEFAULT_VERSION,
) -> None:
    """Raise OSError if `write_rows` could not write its file, before anything is paid for
    (a read-only folder, a path over the system's limit). An existing file is not changed."""
    folder = run_dir / FOLDER_NAME
    folder.mkdir(exist_ok=True)
    path = folder / f"{report_name(b_variant, a, layout, pair, version)}.jsonl"
    existed = path.exists()
    with path.open("a", encoding="utf-8"):
        pass
    if not existed:
        path.unlink()


def write_rows(
    run_dir: Path,
    b_variant: str,
    a: SideSpec,
    layout: Layout,
    rows: Sequence[ItemNaturalness],
    *,
    pair: str | None = None,
    version: str = DEFAULT_VERSION,
) -> Path:
    """Write the per-item rows into B's run folder; returns the JSONL path.

    Written as soon as judging ends, before anything is computed from them, so the paid
    judgements are kept even if the summary fails.
    """
    folder = run_dir / FOLDER_NAME
    folder.mkdir(exist_ok=True)
    path = folder / f"{report_name(b_variant, a, layout, pair, version)}.jsonl"
    path.write_text("".join(row.model_dump_json() + "\n" for row in rows), encoding="utf-8")
    return path


def write_report(
    run_dir: Path, report: NaturalnessReport, *, version: str = DEFAULT_VERSION
) -> Path:
    """Write the report next to its rows (`write_rows`); returns the JSON path."""
    folder = run_dir / FOLDER_NAME
    folder.mkdir(exist_ok=True)
    stem = report_name(report.b.variant or "", report.a, report.layout, report.pair, version)
    path = folder / f"{stem}.json"
    path.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return path


def load_reports(run_dir: Path) -> list[NaturalnessReport]:
    """Every naturalness report in a run folder, by file name."""
    folder = run_dir / FOLDER_NAME
    if not folder.is_dir():
        return []
    return [
        NaturalnessReport.model_validate_json(path.read_text(encoding="utf-8"))
        for path in sorted(folder.glob("*.json"))
    ]


def newest_per_direction(reports: Sequence[NaturalnessReport]) -> list[NaturalnessReport]:
    """``reports`` with each direction's summary kept only in the newest report that has it.

    A run can hold one measurement twice: a report on every direction, then a `--pair`
    report on one of them (they are named apart, `report_name`). Shown or recorded side by
    side, nothing would tell the two apart, so the older summary gives way. A summary with
    another judge, template or genre is another measurement and stays. A report left with
    no summary is dropped; the rest keep their order.
    """

    def key(report: NaturalnessReport, pair: str) -> tuple[object, ...]:
        return (
            report.b.variant,
            report.a.run_id,
            report.a.variant,
            report.layout,
            report.genre,
            report.judge_model,
            report.judge_template,
            pair,
        )

    newest: dict[tuple[object, ...], int] = {}
    for index, report in enumerate(reports):
        for summary in report.summaries:
            seen = newest.get(k := key(report, summary.pair))
            if seen is None or reports[seen].created_at <= report.created_at:
                newest[k] = index
    kept = []
    for index, report in enumerate(reports):
        summaries = [s for s in report.summaries if newest[key(report, s.pair)] == index]
        if summaries:
            kept.append(report.model_copy(update={"summaries": summaries}))
    return kept


def find_reports(
    run_dir: Path, b_variant: str, a: SideSpec, layout: Layout = "kept"
) -> list[NaturalnessReport]:
    """B's reports against ``a`` in ``layout``, whether every direction or one (`--pair`)
    was judged, with each direction's summary from the newest (`newest_per_direction`)."""
    return [
        report
        for report in newest_per_direction(load_reports(run_dir))
        if report.b.variant == b_variant
        and (report.a.run_id, report.a.variant) == (a.run_id, a.variant)
        and report.layout == layout
    ]


def now() -> datetime:
    return datetime.now(UTC)


def _number(value: float | None) -> str:
    return "–" if value is None else f"{value:.1f}"


VERDICT_TEXT: Mapping[Verdict, str] = {
    "a": "A reads more native",
    "b": "B reads more native",
    "none": "no difference shown",
}


def render_report(report: NaturalnessReport) -> list[str]:
    """Markdown lines: one row per direction."""
    lines = [
        "",
        f"## Naturalness: {report.b.label} (B) vs {report.a.label} (A)"
        + (", lines flattened" if report.layout == "flattened" else ""),
        "",
        f"Pairwise judge {report.judge_model} ({report.judge_template}), genre "
        f"{report.genre!r}, layout {report.layout}, {report.repeats} repeats with the order "
        "shuffled (seed "
        f"{report.seed}). B's win rate counts a tie as half; the interval is a bootstrap "
        "over items and p tests against no preference (50).",
        "",
        "| Pair | Judged | B win rate | Interval | p | Ties % | First shown won % "
        "| A changed meaning % | B changed meaning % | Verdict |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in report.summaries:
        interval = (
            "–" if s.ci_low is None or s.ci_high is None else f"[{s.ci_low:.1f}, {s.ci_high:.1f}]"
        )
        lines.append(
            f"| {s.pair} | {s.judged}/{s.items} | {_number(s.b_win_rate)} | {interval} "
            f"| {'–' if s.p_value is None else f'{s.p_value:.3f}'} | {_number(s.tie_share)} "
            f"| {_number(s.first_preferred_share)} | {_number(s.meaning_changed_a)} "
            f"| {_number(s.meaning_changed_b)} | {VERDICT_TEXT[s.verdict]} |"
        )
    failed = sum(s.failed_repeats for s in report.summaries)
    unparsed = sum(s.unparsed for s in report.summaries)
    if failed or unparsed:
        lines += ["", f"{failed} judge call(s) failed and {unparsed} answer(s) were unusable."]
    return lines
