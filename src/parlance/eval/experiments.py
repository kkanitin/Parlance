"""Quality tuning experiments in Postgres (PAR-201): find and compare runs by what changed.

A tuning experiment is one variant of a scored eval run (`eval-score`). Its record joins
what the run's manifest says it was configured with (dataset, prompt template, model,
features, translation memory, glossary) with how it was scored (`scorecard.json`: judge
model and repeats, weights), its scorecard summary per direction and its speed and
translation cost per direction (`speed.json`, PAR-229) and its naturalness against another
run or the reference per direction (`naturalness/*.json`, PAR-218). Recording is an explicit step
(`parlance experiments record RUN`): an eval never needs a database.

Only configuration and scores are stored, never source or translated text.
"""

import threading
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, Field
from sqlalchemy import Engine, delete, insert, select

from parlance.db import experiment, experiment_naturalness, experiment_score, experiment_speed
from parlance.eval.naturalness import NaturalnessReport, load_reports, newest_per_direction
from parlance.eval.speed import STAGE_ORDER, SpeedReport, SpeedRow, describe_machine
from parlance.scoring.models import GATE_NAMES

# The configuration fields `experiments show` compares, in display order.
CONFIG_FIELDS: tuple[str, ...] = (
    "dataset_version",
    "dataset_file",
    "dataset_sha256",
    "subset",
    "items",
    "target_locales",
    "engine",
    "machine",
    "model",
    "temperature",
    "prompt_template",
    "features",
    "memory_limit",
    "memory_min_score",
    "memory_embedder",
    "memory_sha256",
    "glossary_source",
    "glossary_sha256",
    "critic_model",
    "critique_template",
    "judge_repeats",
    "metric_name",
    "weight_mqm",
    "weight_terminology",
    "weight_metric",
    "critical_cap",
    "concurrency",
    "measured_on",
    "git_sha",
)
SCORE_FIELDS: tuple[str, ...] = (
    "scored",
    "l1_failed_items",
    "terminology_adherence",
    "terminology_consistency",
    "metric",
    "mqm",
    "mqm_major_per_500_words",
    "mqm_minor_per_500_words",
    "overall",
    "judge_cost_usd",
)
# The speed fields `experiments show` prints, in display order (PAR-229).
SPEED_FIELDS: tuple[str, ...] = (
    "translated",
    "timed",
    "item_ms_p50",
    "item_ms_p95",
    "segment_ms_p50",
    "segment_ms_p95",
    "model_ms_per_segment_p50",
    "document_ms_mean",
    *(f"{stage}_ms_per_segment" for stage in STAGE_ORDER),
    "model_calls_per_segment",
    "input_tokens_per_segment",
    "output_tokens_per_segment",
    "translation_cost_usd",
    "cost_usd_per_1k_segments",
    "rate_limit_retries",
    "retry_ms",
)


class Experiment(BaseModel):
    """One (run, variant): its configuration."""

    run_id: str
    variant: str
    started_at: datetime | None = None
    dataset_version: str | None = None
    dataset_file: str
    dataset_sha256: str
    subset: str | None = None
    items: int
    target_locales: str | None = None
    git_sha: str | None = None
    engine: str
    machine: str | None = None
    model: str | None = None
    temperature: float | None = None
    prompt_template: str | None = None
    features: str
    memory_limit: int | None = None
    memory_min_score: float | None = None
    memory_embedder: str | None = None
    memory_sha256: str | None = None
    glossary_source: str | None = None
    glossary_sha256: str | None = None
    critic_model: str | None = None
    critique_template: str | None = None
    judge_repeats: int
    metric_name: str | None = None
    weight_mqm: float
    weight_terminology: float
    weight_metric: float
    critical_cap: float
    concurrency: int | None = None  # speed conditions (PAR-229); None in runs before
    measured_on: str | None = None


class ExperimentScore(BaseModel):
    """The scorecard summary of an experiment in one direction."""

    pair: str
    items: int
    scored: int
    l1_failed_items: int
    gate_facts: int
    gate_negation: int
    gate_identifiers: int
    gate_omission: int
    gate_format: int
    terminology_adherence: float | None = None
    terminology_consistency: float | None = None
    metric: float | None = None
    mqm: float | None = None
    mqm_major_per_500_words: float | None = None
    mqm_minor_per_500_words: float | None = None
    english_words: int
    overall: float | None = None
    judge_cost_usd: float | None = None  # the scoring critic's, not the translation's


class ExperimentSpeed(BaseModel):
    """An experiment's speed and translation cost in one direction (`eval/speed.py`)."""

    pair: str
    translated: int
    segments: int
    timed: int
    item_ms_p50: float | None = None
    item_ms_p95: float | None = None
    segment_ms_p50: float | None = None
    segment_ms_p95: float | None = None
    model_ms_per_segment_p50: float | None = None
    model_ms_per_segment_p95: float | None = None
    documents: int = 0
    document_ms_mean: float | None = None
    document_ms_p95: float | None = None
    document_context_ms_per_segment: float | None = None
    retrieve_ms_per_segment: float | None = None
    translate_ms_per_segment: float | None = None
    critique_ms_per_segment: float | None = None
    refine_ms_per_segment: float | None = None
    naturalize_ms_per_segment: float | None = None
    quality_ms_per_segment: float | None = None
    check_ms_per_segment: float | None = None
    model_calls_per_segment: float | None = None
    input_tokens_per_segment: float | None = None
    output_tokens_per_segment: float | None = None
    translation_cost_usd: float | None = None
    cost_usd_per_1k_segments: float | None = None
    pricing: str | None = None
    rate_limit_retries: int = 0
    retry_ms: float = 0.0

    @classmethod
    def from_row(cls, row: SpeedRow) -> "ExperimentSpeed":
        stages = row.stage_ms_per_segment or {}
        return cls(
            pair=row.pair,
            translated=row.translated,
            segments=row.segments,
            timed=row.timed,
            item_ms_p50=row.item_ms_p50,
            item_ms_p95=row.item_ms_p95,
            segment_ms_p50=row.segment_ms_p50,
            segment_ms_p95=row.segment_ms_p95,
            model_ms_per_segment_p50=row.model_ms_per_segment_p50,
            model_ms_per_segment_p95=row.model_ms_per_segment_p95,
            documents=row.documents,
            document_ms_mean=row.document_ms_mean,
            document_ms_p95=row.document_ms_p95,
            **{f"{stage}_ms_per_segment": stages.get(stage) for stage in STAGE_ORDER},
            model_calls_per_segment=row.model_calls_per_segment,
            input_tokens_per_segment=row.input_tokens_per_segment,
            output_tokens_per_segment=row.output_tokens_per_segment,
            translation_cost_usd=row.cost_usd,
            cost_usd_per_1k_segments=row.cost_usd_per_1k_segments,
            pricing=",".join(row.pricing) or None,
            rate_limit_retries=row.rate_limit_retries,
            retry_ms=row.retry_ms,
        )


class ExperimentNaturalness(BaseModel):
    """An experiment's (B's) naturalness against A in one direction (`eval/naturalness.py`)."""

    pair: str
    against_run_id: str | None = None  # None: the dataset reference
    against_variant: str | None = None
    genre: str
    layout: str = "kept"
    judge_model: str
    judge_template: str
    repeats: int
    seed: int
    items: int
    judged: int
    win_rate: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    p_value: float | None = None
    verdict: str = "none"
    tie_share: float | None = None
    first_preferred_share: float | None = None
    meaning_changed_against: float | None = None
    meaning_changed_self: float | None = None
    unparsed: int = 0
    failed_repeats: int = 0
    judge_cost_usd: float | None = None

    @property
    def against(self) -> str:
        if self.against_run_id is None:
            return "reference"
        return f"{self.against_run_id}:{self.against_variant}"

    @classmethod
    def from_report(cls, report: NaturalnessReport) -> list["ExperimentNaturalness"]:
        return [
            cls(
                pair=s.pair,
                against_run_id=report.a.run_id,
                against_variant=report.a.variant,
                genre=report.genre,
                layout=report.layout,
                judge_model=report.judge_model,
                judge_template=report.judge_template,
                repeats=report.repeats,
                seed=report.seed,
                items=s.items,
                judged=s.judged,
                win_rate=s.b_win_rate,
                ci_low=s.ci_low,
                ci_high=s.ci_high,
                p_value=s.p_value,
                verdict=s.verdict,
                tie_share=s.tie_share,
                first_preferred_share=s.first_preferred_share,
                meaning_changed_against=s.meaning_changed_a,
                meaning_changed_self=s.meaning_changed_b,
                unparsed=s.unparsed,
                failed_repeats=s.failed_repeats,
                judge_cost_usd=s.cost_usd,
            )
            for s in report.summaries
        ]


class ExperimentRecord(BaseModel):
    """An experiment, its scores and its speed, as stored."""

    experiment: Experiment
    scores: list[ExperimentScore]
    speed: list[ExperimentSpeed] = Field(default_factory=list)  # none for a run without
    naturalness: list[ExperimentNaturalness] = Field(default_factory=list)  # PAR-218
    id: int | None = None
    recorded_at: datetime | None = None

    @property
    def label(self) -> str:
        return f"{self.experiment.run_id}:{self.experiment.variant}"


# Features that switch an LLM variant to the document template (`ModeFeatures.document_template`).
DOCUMENT_TEMPLATE_FEATURES = ("stable_prefix", "summary", "defined_terms", "window")
MACHINES = ("google", "deepl")


def _prompt_template(
    manifest: Mapping[str, Any], variant: str, engine: str, features: Mapping[str, Any]
) -> str | None:
    """The template the variant ran on: the manifest's per-variant record, or, for a run
    made before it, the document template for a document feature, else the default one.

    `stable_prefix` alone needs no per-document state, so an older run lists such a variant
    in no `document_context`; it is recorded as None rather than as the default template.
    """
    if engine != "llm":
        return None
    recorded: str | None = (manifest.get("variant_prompt_templates") or {}).get(variant)
    if recorded is not None:
        return recorded
    if any(features.get(name) for name in DOCUMENT_TEMPLATE_FEATURES):
        document: str | None = (manifest.get("document_context") or {}).get("prompt_template")
        return document
    template: str | None = manifest.get("prompt_template")
    return template


def _machine(variant: str, engine: str, features: Mapping[str, Any]) -> str | None:
    """The machine translator of a `machine` variant; older runs name it by the label only."""
    if engine != "machine":
        return None
    machine: str | None = features.get("machine")
    return machine or (variant if variant in MACHINES else None)


def _model(
    manifest: Mapping[str, Any], variant: str, engine: str, machine: str | None
) -> str | None:
    if engine == "machine":  # never the LLM: a run before PAR-203 recorded no translator
        model: str | None = (
            (manifest.get("machine_translators") or {}).get(machine or "", {}).get("model")
        )
        return model
    model = (manifest.get("variant_models") or {}).get(variant) or manifest.get("llm_model")
    return model


def _started_at(value: object) -> datetime | None:
    return datetime.fromisoformat(value) if isinstance(value, str) else None


def _target_locales(manifest: Mapping[str, Any]) -> str | None:
    """The run's `--target-locale` overrides, as "en=en-US"; None without any."""
    overrides: Mapping[str, str] = manifest.get("target_locale_overrides") or {}
    return ",".join(f"{lang}={locale}" for lang, locale in sorted(overrides.items())) or None


def recorded_run_id(run_dir: Path, manifest: Mapping[str, Any]) -> str:
    """The run's stable id: the name eval gave its folder, whatever it is called now.

    Committed runs are renamed (`docs/results/<round>/run-1`), so the folder name is not
    unique. A manifest records the id (`run_id`); an older one is named by its start time,
    as eval named the folder (a second run in the same second got a `-2` it cannot show).
    """
    recorded = manifest.get("run_id")
    if isinstance(recorded, str) and recorded:
        return recorded
    started = _started_at(manifest.get("started_at"))
    # `cli_common.run_id`'s format, not imported: it would load the whole pipeline here.
    return started.strftime("%Y%m%dT%H%M%SZ") if started is not None else run_dir.name


def experiment_records(
    run_dir: Path,
    manifest: Mapping[str, Any],
    scorecard: Mapping[str, Any],
    speed: SpeedReport | None = None,
) -> list[ExperimentRecord]:
    """One record per variant of a scored run, from its manifest, scorecard.json and its
    speed (`speed.run_speed`; None for none)."""
    speed_by_variant: dict[str, list[ExperimentSpeed]] = {}
    for row in speed.rows if speed is not None else []:
        speed_by_variant.setdefault(row.variant, []).append(ExperimentSpeed.from_row(row))
    naturalness_by_variant: dict[str, list[ExperimentNaturalness]] = {}
    # One row per measurement: a later `--pair` report replaces that direction of an
    # earlier one (`newest_per_direction`).
    for report in newest_per_direction(load_reports(run_dir)):
        naturalness_by_variant.setdefault(report.b.variant or "", []).extend(
            ExperimentNaturalness.from_report(report)
        )
    memory = manifest.get("translation_memory") or {}
    snapshot = memory.get("snapshot") or {}
    weights = scorecard["weights"]
    summaries: dict[str, list[Mapping[str, Any]]] = {}
    for summary in scorecard["summary"]:
        summaries.setdefault(summary["variant"], []).append(summary)
    records = []
    for variant, rows in summaries.items():
        features = (manifest.get("feature_sets") or {}).get(variant, {})
        engine = features.get("engine", "llm")
        machine = _machine(variant, engine, features)
        uses_memory = bool(features.get("memory"))
        enabled = [name for name, on in features.items() if on is True]
        subset = manifest.get("subset") or {}
        records.append(
            ExperimentRecord(
                experiment=Experiment(
                    run_id=recorded_run_id(run_dir, manifest),
                    variant=variant,
                    started_at=_started_at(manifest.get("started_at")),
                    dataset_version=manifest.get("dataset_version"),
                    dataset_file=Path(manifest["dataset"]).name,
                    dataset_sha256=manifest["dataset_sha256"],
                    subset=subset.get("name"),
                    items=int(manifest["items"]),
                    target_locales=_target_locales(manifest),
                    git_sha=manifest.get("git_sha"),
                    engine=engine,
                    machine=machine,
                    model=_model(manifest, variant, engine, machine),
                    temperature=manifest.get("llm_temperature") if engine == "llm" else None,
                    prompt_template=_prompt_template(manifest, variant, engine, features),
                    features="+".join(enabled),
                    memory_limit=memory.get("limit") if uses_memory else None,
                    memory_min_score=memory.get("min_score") if uses_memory else None,
                    memory_embedder=snapshot.get("embedder") if uses_memory else None,
                    memory_sha256=snapshot.get("sha256") if uses_memory else None,
                    glossary_source=manifest.get("glossary_source"),
                    glossary_sha256=manifest.get("glossary_sha256"),
                    critic_model=scorecard.get("critic_model"),
                    critique_template=scorecard.get("critique_template"),
                    judge_repeats=int(scorecard.get("judge_repeats", 0)),
                    metric_name=next(
                        (r["metric_name"] for r in rows if r.get("metric_name")), None
                    ),
                    weight_mqm=weights["mqm"],
                    weight_terminology=weights["terminology"],
                    weight_metric=weights["metric"],
                    critical_cap=scorecard["critical_cap"],
                    concurrency=manifest.get("concurrency"),
                    measured_on=describe_machine(manifest.get("machine")),
                ),
                scores=[_score(row) for row in rows],
                speed=sorted(speed_by_variant.get(variant, []), key=lambda s: s.pair),
                naturalness=sorted(
                    naturalness_by_variant.get(variant, []),
                    key=lambda n: (n.pair, n.against, n.layout),
                ),
            )
        )
    return records


def _score(summary: Mapping[str, Any]) -> ExperimentScore:
    gates = summary["gate_failures"]
    return ExperimentScore(
        pair=summary["pair"],
        items=summary["items"],
        scored=summary["scored"],
        l1_failed_items=summary["l1_failed_items"],
        **{f"gate_{gate}": int(gates.get(gate, 0)) for gate in GATE_NAMES},
        terminology_adherence=summary.get("terminology_adherence"),
        terminology_consistency=summary.get("terminology_consistency"),
        metric=summary.get("metric"),
        mqm=summary.get("mqm"),
        mqm_major_per_500_words=summary.get("mqm_major_per_500_words"),
        mqm_minor_per_500_words=summary.get("mqm_minor_per_500_words"),
        english_words=summary.get("english_words", 0),
        overall=summary.get("overall"),
        judge_cost_usd=summary.get("cost_usd"),  # scorecard.json's name for the critic's cost
    )


class ExperimentRepository(Protocol):
    """Where experiment records live."""

    def save(self, record: ExperimentRecord) -> int:
        """Store ``record``, replacing an earlier record of the same run and variant."""
        ...

    def all(self) -> list[ExperimentRecord]:
        """Every record, oldest run first."""
        ...

    def find(self, run_id: str) -> list[ExperimentRecord]:
        """The records of one run (one per variant)."""
        ...


class InMemoryExperimentRepository:
    """Keeps records in a dict (tests)."""

    def __init__(self) -> None:
        self._records: dict[tuple[str, str], ExperimentRecord] = {}
        self._lock = threading.Lock()
        self._next = 1

    def save(self, record: ExperimentRecord) -> int:
        with self._lock:
            key = (record.experiment.run_id, record.experiment.variant)
            stored = record.model_copy(update={"id": self._next})
            self._next += 1
            self._records[key] = stored
            return self._next - 1

    def all(self) -> list[ExperimentRecord]:
        return sorted(self._records.values(), key=_order)

    def find(self, run_id: str) -> list[ExperimentRecord]:
        return [r for r in self.all() if r.experiment.run_id == run_id]


def _order(record: ExperimentRecord) -> tuple[str, str]:
    started = record.experiment.started_at
    return (started.isoformat() if started else "", record.label)


class PostgresExperimentRepository:
    """`experiment` rows and their score, speed and naturalness rows, in one transaction."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def save(self, record: ExperimentRecord) -> int:
        row = record.experiment.model_dump()
        with self._engine.begin() as conn:
            conn.execute(
                delete(experiment).where(
                    experiment.c.run_id == row["run_id"], experiment.c.variant == row["variant"]
                )
            )
            experiment_id = int(
                conn.execute(
                    insert(experiment).values(**row).returning(experiment.c.id)
                ).scalar_one()
            )
            scores = [{"experiment_id": experiment_id, **s.model_dump()} for s in record.scores]
            if scores:
                conn.execute(insert(experiment_score), scores)
            speed = [{"experiment_id": experiment_id, **s.model_dump()} for s in record.speed]
            if speed:
                conn.execute(insert(experiment_speed), speed)
            naturalness = [
                {"experiment_id": experiment_id, **n.model_dump()} for n in record.naturalness
            ]
            if naturalness:
                conn.execute(insert(experiment_naturalness), naturalness)
        return experiment_id

    def all(self) -> list[ExperimentRecord]:
        return self._select(None)

    def find(self, run_id: str) -> list[ExperimentRecord]:
        return self._select(run_id)

    def _select(self, run_id: str | None) -> list[ExperimentRecord]:
        query = select(experiment)
        if run_id is not None:
            query = query.where(experiment.c.run_id == run_id)
        with self._engine.connect() as conn:
            rows = conn.execute(query).mappings().all()
            ids = [row["id"] for row in rows]
            scores: dict[int, list[ExperimentScore]] = {}
            speed: dict[int, list[ExperimentSpeed]] = {}
            naturalness: dict[int, list[ExperimentNaturalness]] = {}
            if ids:
                naturalness_rows = conn.execute(
                    select(experiment_naturalness)
                    .where(experiment_naturalness.c.experiment_id.in_(ids))
                    .order_by(experiment_naturalness.c.pair, experiment_naturalness.c.id)
                ).mappings()
                for n in naturalness_rows:
                    naturalness.setdefault(n["experiment_id"], []).append(
                        ExperimentNaturalness.model_validate(dict(n))
                    )
                speed_rows = conn.execute(
                    select(experiment_speed)
                    .where(experiment_speed.c.experiment_id.in_(ids))
                    .order_by(experiment_speed.c.pair)
                ).mappings()
                for s in speed_rows:
                    speed.setdefault(s["experiment_id"], []).append(
                        ExperimentSpeed.model_validate(dict(s))
                    )
                score_rows = conn.execute(
                    select(experiment_score)
                    .where(experiment_score.c.experiment_id.in_(ids))
                    .order_by(experiment_score.c.pair)
                ).mappings()
                for s in score_rows:
                    scores.setdefault(s["experiment_id"], []).append(
                        ExperimentScore.model_validate(dict(s))
                    )
        records = [
            ExperimentRecord(
                experiment=Experiment.model_validate(dict(row)),
                scores=scores.get(row["id"], []),
                speed=speed.get(row["id"], []),
                naturalness=naturalness.get(row["id"], []),
                id=row["id"],
                recorded_at=row["recorded_at"],
            )
            for row in rows
        ]
        return sorted(records, key=_order)


class AmbiguousVariantError(LookupError):
    """A run has several variants and the reference named none (or an unknown one)."""


def split_reference(reference: str) -> tuple[str, str | None]:
    """``RUN`` or ``RUN:variant`` -> (run id, variant or None). A run id has no colon."""
    run_id, _, variant = reference.partition(":")
    return run_id, variant or None


def pick(records: Sequence[ExperimentRecord], reference: str) -> ExperimentRecord:
    """The record ``reference`` (``RUN`` or ``RUN:variant``) names among a run's records."""
    _, variant = split_reference(reference)
    if variant is not None:
        for record in records:
            if record.experiment.variant == variant:
                return record
        raise AmbiguousVariantError(
            f"{reference}: no such variant; choose from {[r.experiment.variant for r in records]}"
        )
    if len(records) != 1:
        raise AmbiguousVariantError(
            f"{reference} has {len(records)} variants; name one as RUN:variant, from "
            f"{[r.experiment.variant for r in records]}"
        )
    return records[0]


def changed_fields(a: Experiment, b: Experiment) -> list[str]:
    """The configuration fields whose values differ, in display order."""
    return [name for name in CONFIG_FIELDS if getattr(a, name) != getattr(b, name)]


def _cell(value: object) -> str:
    if value is None or value == "":
        return "–"
    if isinstance(value, float):
        return f"{value:.2f}" if abs(value) < 10 else f"{value:.1f}"
    return str(value)


def render_show(a: ExperimentRecord, b: ExperimentRecord) -> str:
    """Two experiments side by side: changed configuration marked, then results per direction."""
    changed = set(changed_fields(a.experiment, b.experiment))
    lines = [
        f"| Configuration | {a.label} | {b.label} | Changed |",
        "|---|---|---|---|",
    ]
    lines += [
        f"| {name} | {_cell(getattr(a.experiment, name))} | {_cell(getattr(b.experiment, name))} "
        f"| {'**changed**' if name in changed else ''} |"
        for name in CONFIG_FIELDS
    ]
    scores_a = {s.pair: s for s in a.scores}
    scores_b = {s.pair: s for s in b.scores}
    speed_a = {s.pair: s for s in a.speed}
    speed_b = {s.pair: s for s in b.speed}
    for pair in sorted(set(scores_a) | set(scores_b) | set(speed_a) | set(speed_b)):
        sa, sb = scores_a.get(pair), scores_b.get(pair)
        lines += ["", f"**{pair}**", "", f"| Result | {a.label} | {b.label} |", "|---|---|---|"]
        lines += [
            f"| {name} | {_cell(getattr(sa, name) if sa else None)} "
            f"| {_cell(getattr(sb, name) if sb else None)} |"
            for name in SCORE_FIELDS
        ]
        pa, pb = speed_a.get(pair), speed_b.get(pair)
        if pa or pb:
            lines += [
                f"| {name} | {_cell(getattr(pa, name) if pa else None)} "
                f"| {_cell(getattr(pb, name) if pb else None)} |"
                for name in SPEED_FIELDS
            ]
    lines += _naturalness_lines(a, b)
    if a.experiment.dataset_sha256 != b.experiment.dataset_sha256:
        lines += ["", "> The two runs used different test sets; their results do not compare."]
    conditions = ("concurrency", "measured_on")
    if (a.speed or b.speed) and any(
        getattr(a.experiment, name) != getattr(b.experiment, name) for name in conditions
    ):
        lines += [
            "",
            "> The two runs were measured at another concurrency or on another machine; "
            "their speed does not compare.",
        ]
    if (a.experiment.weight_mqm, a.experiment.weight_terminology, a.experiment.weight_metric) != (
        b.experiment.weight_mqm,
        b.experiment.weight_terminology,
        b.experiment.weight_metric,
    ):
        lines += ["", "> The scoring weights differ, so the overall scores do not compare."]
    return "\n".join(lines)


# A naturalness verdict from the experiment's side: it is B, what it was judged against A.
VERDICTS = {"b": "more native", "a": "less native", "none": "no difference shown"}


def _naturalness_lines(a: ExperimentRecord, b: ExperimentRecord) -> list[str]:
    """Each experiment's naturalness rows (PAR-218): what it was judged against, and how."""
    rows = [(r.label, n) for r in (a, b) for n in r.naturalness]
    if not rows:
        return []
    lines = [
        "",
        "**Naturalness** (pairwise judge; win rate = how often the experiment read more "
        "native than what it was judged against, ties half)",
        "",
        "| Experiment | Pair | Against | Genre | Layout | Judge | Judged | Win rate "
        "| Interval | Ties % | First shown won % | Verdict |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for label, n in rows:
        interval = (
            "–" if n.ci_low is None or n.ci_high is None else f"[{n.ci_low:.1f}, {n.ci_high:.1f}]"
        )
        lines.append(
            f"| {label} | {n.pair} | {n.against} | {n.genre} | {n.layout} "
            f"| {n.judge_model} ({n.judge_template}) | {n.judged}/{n.items} "
            f"| {_cell(n.win_rate)} | {interval} | {_cell(n.tie_share)} "
            f"| {_cell(n.first_preferred_share)} | {VERDICTS.get(n.verdict, n.verdict)} |"
        )
    if len({(n.judge_model, n.judge_template) for _, n in rows}) > 1:
        lines += [
            "",
            "> The naturalness judges differ (model or prompt), so their win rates do not compare.",
        ]
    return lines


def render_list(records: Sequence[ExperimentRecord]) -> str:
    """One line per experiment and direction: what it ran on and its overall score."""
    lines = [
        "| Experiment | Started | Dataset | Model | Features | Pair | L1 failed | Overall "
        "| Segment ms p50 | Cost / 1k segments |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for record in records:
        e = record.experiment
        started = e.started_at.strftime("%Y-%m-%d %H:%M") if e.started_at else "–"
        dataset = e.subset or e.dataset_file
        speed = {s.pair: s for s in record.speed}
        for s in record.scores:
            p = speed.get(s.pair)
            lines.append(
                f"| {record.label} | {started} | {dataset} | {e.model or '–'} | "
                f"{e.features or '–'} | {s.pair} | {s.l1_failed_items}/{s.scored} | "
                f"{_cell(s.overall)} | {_cell(p.segment_ms_p50 if p else None)} | "
                f"{_cell(p.cost_usd_per_1k_segments if p else None)} |"
            )
    return "\n".join(lines)
