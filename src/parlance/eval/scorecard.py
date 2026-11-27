"""Score a stored eval run with the translation scorecard (PAR-201, PAR-188).

An eval run measures chrF and term accuracy; the PAR-188 scorecard (L1 gates, L2
terminology, L3 metric, L4 MQM, overall) is what quality tuning (PAR-198) compares runs
on. `score_run` sends every (item, variant) output of a run through the existing
`Scorer` **unchanged**: the item's source, the output and the reference, in the item's
languages and domain, scored against the glossary the run used. Nothing here changes the
scoring method, its weights or a translation.

Only scores are written, never text: `scorecards.jsonl` holds one `ItemScores` row per
(item, variant) and `scorecard.json` the scoring configuration and one `ScoreSummary` per
(variant, direction). Both directions are always reported apart.

Run-level numbers are plain means over the scored items (each item is one scorecard
document), so two runs on the same items can be paired item by item (`eval-compare`):

- **L1**: items with at least one failed gate, and failures per gate;
- **L2**: mean glossary adherence over items with a glossary term; consistency from the
  eval manifest (terms rendered one way ÷ repeated terms, per direction);
- **L3**, **L4 MQM**, **overall**: means over the items where the layer ran;
- **MQM error rates**: major and minor errors per 500 English-side words (the source of
  en→th, the reference of th→en, so the denominator is the same for every run).
"""

import hashlib
import json
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from parlance.eval.dataset import EvalItem
from parlance.eval.runner import DEFAULT_BACKOFF, ItemResult, RateLimitBackoff
from parlance.models import GlossaryTerm, MqmSeverity
from parlance.profiles import get_profile
from parlance.scoring.models import GATE_NAMES, DocumentScorecard, ScoringRequest
from parlance.scoring.mqm import target_words
from parlance.scoring.scorer import Scorer
from parlance.translators.base import is_rate_limit

SCORECARDS_NAME = "scorecards.jsonl"
SCORECARD_NAME = "scorecard.json"
WORDS_PER_RATE = 500  # MQM error rates are per ~500 English-side words (PAR-198)
SEVERITIES: tuple[MqmSeverity, ...] = ("minor", "major", "critical")
NOT_SCORED = "not translated (error or unsupported)"


class Spread(BaseModel):
    """How much a score moved between judge repeats (PAR-202)."""

    low: float
    high: float
    stdev: float


class ItemScores(BaseModel):
    """The scorecard of one (item, variant), without any text."""

    item_id: str
    variant: str
    pair: str
    doc_id: str
    source_words: int
    english_words: int
    failed_gates: list[str] = Field(default_factory=list)
    capped: bool = False
    terminology: float | None = None  # glossary adherence; None with no glossary term
    metric: float | None = None
    metric_name: str | None = None
    mqm: float | None = None
    overall: float | None = None
    mqm_errors: dict[str, float] = Field(default_factory=dict)  # by severity
    translationese: float | None = None
    cost_usd: float | None = None
    repeats: int = 1  # judge runs averaged into this row (PAR-202)
    mqm_spread: Spread | None = None
    overall_spread: Spread | None = None
    scored: bool = True
    reason: str | None = None  # why the item has no scorecard


class ScoreSummary(BaseModel):
    """The scorecard of one variant in one direction, over its scored items."""

    variant: str
    pair: str
    items: int
    scored: int
    l1_failed_items: int
    gate_failures: dict[str, int]
    terminology_adherence: float | None
    terminology_items: int
    terminology_consistency: float | None
    metric: float | None
    metric_name: str | None
    mqm: float | None
    mqm_items: int
    mqm_major_per_500_words: float | None
    mqm_minor_per_500_words: float | None
    english_words: int
    overall: float | None
    cost_usd: float | None


def english_words(item: EvalItem) -> int:
    """Words of the item's English side (source of en→x, reference of x→en); 0 without."""
    if item.source_lang == "en":
        return target_words(item.source, get_profile("en"))
    if item.target_lang == "en":
        return target_words(item.reference, get_profile("en"))
    return 0


def scoring_request(result: ItemResult, item: EvalItem) -> ScoringRequest:
    """What the scorer is asked: the run's output for ``item``, with its reference."""
    return ScoringRequest(
        source_text=item.source,
        translation_text=result.hypothesis or "",
        reference_text=item.reference,
        source_lang=item.source_lang,
        target_lang=item.target_lang,
        source_locale=item.source_locale,
        target_locale=item.target_locale,
        domain=item.domain,
    )


def item_scores(result: ItemResult, item: EvalItem, card: DocumentScorecard) -> ItemScores:
    """The text-free row of one scorecard."""
    mqm_errors = Counter(error.severity for error in card.errors if error.layer == "mqm")
    return ItemScores(
        item_id=result.item_id,
        variant=result.mode,
        pair=result.pair,
        doc_id=result.doc_id,
        source_words=card.source_words,
        english_words=english_words(item),
        failed_gates=[gate.gate for gate in card.gates if gate.passed is False],
        capped=card.capped,
        terminology=card.terminology_adherence.score,
        metric=card.metric.score,
        metric_name=card.metric_name,
        mqm=card.mqm.score,
        overall=card.overall.score,
        mqm_errors={severity: float(mqm_errors[severity]) for severity in SEVERITIES}
        if card.mqm.score is not None
        else {},
        translationese=None if card.translationese_count is None else card.translationese_count,
        cost_usd=card.usage.cost_usd,
    )


def unscored(result: ItemResult, item: EvalItem) -> ItemScores:
    return ItemScores(
        item_id=result.item_id,
        variant=result.mode,
        pair=result.pair,
        doc_id=result.doc_id,
        source_words=0,
        english_words=english_words(item),
        scored=False,
        reason=NOT_SCORED,
    )


def score_with_retries(
    scorer: Scorer,
    request: ScoringRequest,
    backoff: RateLimitBackoff = DEFAULT_BACKOFF,
    sleep: Callable[[float], None] = time.sleep,
) -> DocumentScorecard:
    """`Scorer.score`, retrying a rate-limited critic call with eval's backoff."""
    retries = 0
    while True:
        try:
            return scorer.score(request)
        except Exception as exc:
            if not is_rate_limit(exc) or retries >= backoff.max_retries:
                raise
            sleep(backoff.delay(retries))
            retries += 1


def score_run(
    results: Sequence[ItemResult],
    items: Mapping[str, EvalItem],
    scorer: Scorer,
    *,
    concurrency: int = 1,
    backoff: RateLimitBackoff = DEFAULT_BACKOFF,
    sleep: Callable[[float], None] = time.sleep,
    on_progress: Callable[[ItemScores], None] | None = None,
) -> list[ItemScores]:
    """One `ItemScores` per result, in the run's order; untranslated items are unscored."""

    def one(result: ItemResult) -> ItemScores:
        item = items[result.item_id]
        if result.hypothesis is None:
            row = unscored(result, item)
        else:
            card = score_with_retries(scorer, scoring_request(result, item), backoff, sleep)
            row = item_scores(result, item, card)
        if on_progress is not None:
            on_progress(row)
        return row

    if concurrency <= 1:
        return [one(result) for result in results]
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        return list(pool.map(one, results))


def _mean(values: Iterable[float | None]) -> tuple[float | None, int]:
    present = [v for v in values if v is not None]
    return (sum(present) / len(present) if present else None), len(present)


def _consistency(rows: Sequence[Mapping[str, Any]], variant: str, pair: str) -> float | None:
    """Terms rendered one way ÷ repeated terms over the documents of (variant, pair), in
    percent, from the eval manifest's `consistency` rows; None when no term repeats."""
    matching = [r for r in rows if r.get("variant") == variant and r.get("pair") == pair]
    terms = sum(int(r.get("terms", 0)) for r in matching)
    return 100 * sum(int(r.get("one_way", 0)) for r in matching) / terms if terms else None


def summarize_scores(
    scores: Sequence[ItemScores], consistency: Sequence[Mapping[str, Any]] = ()
) -> list[ScoreSummary]:
    """One summary per (variant, direction), sorted by direction then variant."""
    groups: dict[tuple[str, str], list[ItemScores]] = defaultdict(list)
    for row in scores:
        groups[(row.pair, row.variant)].append(row)
    summaries = []
    for (pair, variant), group in sorted(groups.items()):
        scored = [r for r in group if r.scored]
        with_mqm = [r for r in scored if r.mqm is not None]
        words = sum(r.english_words for r in with_mqm)
        terminology, terminology_items = _mean(r.terminology for r in scored)
        mqm, mqm_items = _mean(r.mqm for r in scored)
        costs = [r.cost_usd for r in scored if r.cost_usd is not None]

        def rate(severity: str, rows: list[ItemScores] = with_mqm, words: int = words) -> float:
            return WORDS_PER_RATE * sum(r.mqm_errors.get(severity, 0.0) for r in rows) / words

        names = sorted({r.metric_name for r in scored if r.metric_name})
        summaries.append(
            ScoreSummary(
                variant=variant,
                pair=pair,
                items=len(group),
                scored=len(scored),
                l1_failed_items=sum(bool(r.failed_gates) for r in scored),
                gate_failures={
                    gate: sum(gate in r.failed_gates for r in scored) for gate in GATE_NAMES
                },
                terminology_adherence=terminology,
                terminology_items=terminology_items,
                terminology_consistency=_consistency(consistency, variant, pair),
                metric=_mean(r.metric for r in scored)[0],
                metric_name=", ".join(names) or None,
                mqm=mqm,
                mqm_items=mqm_items,
                mqm_major_per_500_words=rate("major") if words else None,
                mqm_minor_per_500_words=rate("minor") if words else None,
                english_words=words,
                overall=_mean(r.overall for r in scored)[0],
                cost_usd=sum(costs) if costs else None,
            )
        )
    return summaries


def glossary_sha256(terms: Iterable[GlossaryTerm]) -> str:
    """A content hash of the glossary terms a run used, whatever their source (PAR-201)."""
    rows = sorted(json.dumps(t.model_dump(), sort_keys=True, ensure_ascii=False) for t in terms)
    return hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()


def write_scorecards(
    run_dir: Path,
    scores: Sequence[ItemScores],
    summaries: Sequence[ScoreSummary],
    config: Mapping[str, Any],
) -> None:
    """Write `scorecards.jsonl` and `scorecard.json` into ``run_dir``."""
    (run_dir / SCORECARDS_NAME).write_text(
        "".join(row.model_dump_json() + "\n" for row in scores), encoding="utf-8", newline="\n"
    )
    record = {**config, "summary": [s.model_dump() for s in summaries]}
    (run_dir / SCORECARD_NAME).write_text(
        json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )


def load_scores(run_dir: Path) -> list[ItemScores]:
    """The `scorecards.jsonl` of a run scored with `eval-score`."""
    path = run_dir / SCORECARDS_NAME
    return [
        ItemScores.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def load_scorecard(run_dir: Path) -> dict[str, Any]:
    """The `scorecard.json` of a run scored with `eval-score`."""
    loaded: dict[str, Any] = json.loads((run_dir / SCORECARD_NAME).read_text(encoding="utf-8"))
    return loaded
