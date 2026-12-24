"""Experiment records (PAR-201): built from a scored run, compared, and text-free."""

from pathlib import Path

import pytest
from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text
from sqlalchemy.exc import DataError
from typer.testing import CliRunner

from parlance import cli
from parlance.config import PROJECT_ROOT
from parlance.db import (
    MAX_LABEL_LENGTH,
    experiment,
    experiment_naturalness,
    experiment_score,
    experiment_speed,
    metadata,
)
from parlance.eval import experiments_cli
from parlance.eval.experiments import (
    CONFIG_FIELDS,
    AmbiguousVariantError,
    Experiment,
    ExperimentNaturalness,
    ExperimentRecord,
    ExperimentScore,
    ExperimentSpeed,
    InMemoryExperimentRepository,
    _prompt_template,
    changed_fields,
    experiment_records,
    pick,
    render_list,
    render_show,
)
from parlance.eval.runner import ItemResult
from parlance.eval.scorecard import load_scorecard
from parlance.eval.scoring_cli import read_manifest
from parlance.eval.speed import SPEED_FILE, SpeedReport, SpeedRow, read_speed, run_speed
from parlance.pipeline.modes import FEATURE_NAMES
from tests.eval_runs import eval_run, score

MAX_NAME_LENGTH = 128
# Variant labels: built from feature and model names, so they may be longer.
LABELS = {"experiment.variant", "experiment.features", "experiment_naturalness.against_variant"}


def _record(**changes: object) -> ExperimentRecord:
    base = Experiment(
        run_id="run-a",
        variant="full",
        dataset_file="test_set.tuning.jsonl",
        dataset_sha256="a" * 64,
        items=100,
        engine="llm",
        model="anthropic/claude-sonnet-5-5",
        temperature=0.0,
        prompt_template="translate.v1@8efe4b52",
        features="domain+glossary+register+context+memory",
        judge_repeats=3,
        weight_mqm=0.5,
        weight_terminology=0.3,
        weight_metric=0.2,
        critical_cap=0.0,
    )
    return ExperimentRecord(experiment=base.model_copy(update=changes), scores=[])


def test_no_text_column() -> None:
    for table in (experiment, experiment_score, experiment_speed, experiment_naturalness):
        for column in table.columns:
            assert not isinstance(column.type, Text), f"{table.name}.{column.name} is Text"
            assert isinstance(column.type, Integer | Float | Boolean | DateTime | String)
            if isinstance(column.type, String):
                assert column.type.length is not None
                name = f"{table.name}.{column.name}"
                limit = MAX_LABEL_LENGTH if name in LABELS else MAX_NAME_LENGTH
                assert column.type.length <= limit, name


def test_every_feature_on_a_named_model_fits_the_label_columns() -> None:
    features = "+".join(FEATURE_NAMES)
    label = f"llm[{features}]-no-domain@anthropic/claude-sonnet-5-5"
    assert len(features) > MAX_NAME_LENGTH
    for name in LABELS:
        table, column = name.split(".")
        kind = metadata.tables[table].c[column].type
        assert isinstance(kind, String)
        assert kind.length is not None
        assert len(label) <= kind.length, name


def test_a_refused_value_is_not_reported_as_a_database_that_is_down(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Refusing(InMemoryExperimentRepository):
        def save(self, record: ExperimentRecord) -> int:
            raise DataError("INSERT", {}, Exception("value too long"))

    run_dir = eval_run(tmp_path, monkeypatch)
    score(run_dir, monkeypatch)
    monkeypatch.setattr(experiments_cli, "build_repository", Refusing)
    result = CliRunner().invoke(cli.app, ["experiments", "record", str(run_dir)])
    assert result.exit_code == 2
    assert "value too long" in result.output
    assert "is Postgres running" not in result.output


def test_models_match_the_tables() -> None:
    generated = {"id", "recorded_at"}
    assert set(Experiment.model_fields) == set(experiment.c.keys()) - generated
    assert set(ExperimentScore.model_fields) == set(experiment_score.c.keys()) - {
        "id",
        "experiment_id",
    }
    assert set(ExperimentSpeed.model_fields) == set(experiment_speed.c.keys()) - {
        "id",
        "experiment_id",
    }
    assert set(ExperimentNaturalness.model_fields) == set(experiment_naturalness.c.keys()) - {
        "id",
        "experiment_id",
    }
    assert set(CONFIG_FIELDS) <= set(Experiment.model_fields)


def test_the_compare_view_marks_exactly_the_fields_that_differ() -> None:
    a = _record()
    b = _record(run_id="run-b", prompt_template="translate.v2@12345678", glossary_sha256="b" * 64)
    assert changed_fields(a.experiment, b.experiment) == ["prompt_template", "glossary_sha256"]
    text = render_show(a, b)
    marked = [line.split("|")[1].strip() for line in text.splitlines() if "**changed**" in line]
    assert marked == ["prompt_template", "glossary_sha256"]
    assert changed_fields(a.experiment, a.experiment) == []
    assert "different test sets" in render_show(a, _record(run_id="c", dataset_sha256="c" * 64))
    assert "weights differ" in render_show(a, _record(run_id="c", weight_mqm=0.6))


def _judged_by(run_id: str, template: str) -> ExperimentRecord:
    row = ExperimentNaturalness(
        pair="en->th",
        genre="news",
        judge_model="critic",
        judge_template=template,
        repeats=3,
        seed=1,
        items=30,
        judged=30,
        win_rate=80.0,
    )
    return _record(run_id=run_id).model_copy(update={"naturalness": [row]})


def test_show_names_the_naturalness_judge_and_warns_when_the_judges_differ() -> None:
    v1 = _judged_by("a", "naturalness.v1@00000000")
    v2 = _judged_by("b", "naturalness.v2@11111111")
    shown = render_show(v1, v2)
    assert "| critic (naturalness.v1@00000000) | 30/30 |" in shown
    assert "| critic (naturalness.v2@11111111) | 30/30 |" in shown
    assert "naturalness judges differ" in shown
    same = render_show(v1, _judged_by("b", "naturalness.v1@00000000"))
    assert "naturalness judges differ" not in same


def test_a_run_with_several_variants_needs_one_named() -> None:
    records = [_record(), _record(variant="plain")]
    assert pick(records, "run-a:plain").experiment.variant == "plain"
    with pytest.raises(AmbiguousVariantError, match="2 variants"):
        pick(records, "run-a")
    with pytest.raises(AmbiguousVariantError, match="no such variant"):
        pick(records, "run-a:google")
    assert pick(records[:1], "run-a").experiment.variant == "full"


def test_records_come_from_the_manifest_and_scorecard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch)
    score(run_dir, monkeypatch)
    records = experiment_records(run_dir, read_manifest(run_dir), load_scorecard(run_dir))
    by_variant = {r.experiment.variant: r for r in records}
    assert set(by_variant) == {"plain", "glossary"}
    glossary = by_variant["glossary"].experiment
    assert glossary.features == "glossary"
    assert glossary.prompt_template is not None
    assert glossary.prompt_template.startswith("translate.v1@")
    assert glossary.model  # the run's LLM
    assert glossary.glossary_sha256 is not None
    assert glossary.judge_repeats == 3
    assert glossary.dataset_file == "smoke.jsonl"
    assert {s.pair for s in by_variant["plain"].scores} == {"en->th", "th->en"}
    assert changed_fields(by_variant["plain"].experiment, glossary) == ["features"]


def test_record_list_and_show_through_the_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = InMemoryExperimentRepository()
    monkeypatch.setattr(experiments_cli, "build_repository", lambda: repository)
    # One runs folder, as in runs/: a second run in the same second gets a "-2" name.
    first = eval_run(tmp_path, monkeypatch, modes="plain")
    second = eval_run(tmp_path, monkeypatch, modes="glossary")
    for run_dir in (first, second):
        score(run_dir, monkeypatch)
        result = CliRunner().invoke(cli.app, ["experiments", "record", str(run_dir)])
        assert result.exit_code == 0, result.output
    # Recording again replaces the run's rows.
    CliRunner().invoke(cli.app, ["experiments", "record", str(first)])
    assert len(repository.all()) == 2

    listed = CliRunner().invoke(cli.app, ["experiments", "list"])
    assert listed.exit_code == 0, listed.output
    assert f"{first.name}:plain" in listed.output

    shown = CliRunner().invoke(cli.app, ["experiments", "show", first.name, second.name])
    assert shown.exit_code == 0, shown.output
    assert "| features | – | glossary | **changed** |" in shown.output
    assert "**en->th**" in shown.output
    assert "**th->en**" in shown.output

    stored = repr(repository.all())
    for line in (first / "results.jsonl").read_text(encoding="utf-8").splitlines():
        result_row = ItemResult.model_validate_json(line)
        for text in (result_row.source, result_row.reference, result_row.hypothesis or ""):
            assert text not in stored


def test_record_needs_a_scored_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run_dir = eval_run(tmp_path, monkeypatch, modes="plain")
    monkeypatch.setattr(experiments_cli, "build_repository", InMemoryExperimentRepository)
    result = CliRunner().invoke(cli.app, ["experiments", "record", str(run_dir)])
    assert result.exit_code == 1
    assert "eval-score" in result.output


ROUND_3 = PROJECT_ROOT / "docs" / "results" / "2026-12-06-tuning-r3-oic-v0.3" / "run-1"


def test_a_committed_stable_prefix_variant_is_recorded_with_its_document_template() -> None:
    """Round 3's run-1 manifest predates `variant_prompt_templates`: its stable_prefix
    variant is in no `document_context`, and its top-level template is translate.v1."""
    records = experiment_records(ROUND_3, read_manifest(ROUND_3), load_scorecard(ROUND_3))
    by_variant = {r.experiment.variant: r.experiment for r in records}
    stable = "llm[domain+glossary+register+context+memory+stable_prefix]"
    summary = "llm[domain+glossary+register+context+memory+summary]"
    assert by_variant[stable].prompt_template == "translate.v3@8e3ebf8f"
    assert by_variant[summary].prompt_template == "translate.v3@8e3ebf8f"
    assert by_variant["full"].prompt_template == "translate.v1@8efe4b52"
    # The folder is renamed run-1; the record keeps the id eval gave the run.
    assert {e.run_id for e in by_variant.values()} == {"20261206T034335Z"}


def test_an_older_stable_prefix_variant_without_document_context_has_no_template() -> None:
    manifest = {
        "prompt_template": "translate.v1@8efe4b52",
        "document_context": None,
        "feature_sets": {"llm[glossary+stable_prefix]": {"engine": "llm", "stable_prefix": True}},
    }
    assert (
        _prompt_template(manifest, "llm[glossary+stable_prefix]", "llm", {"stable_prefix": True})
        is None
    )


def test_a_new_run_records_each_variants_template_and_keeps_its_id_when_renamed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(
        tmp_path, monkeypatch, modes="glossary", extra=("--features", "glossary,stable_prefix")
    )
    score(run_dir, monkeypatch)
    manifest = read_manifest(run_dir)
    templates = manifest["variant_prompt_templates"]
    assert templates["glossary"].startswith("translate.v1@")
    assert templates["llm[glossary+stable_prefix]"].startswith("translate.v2@")
    assert manifest["document_template_version"] == "v2"

    renamed = run_dir.rename(run_dir.with_name("run-1"))
    records = experiment_records(renamed, read_manifest(renamed), load_scorecard(renamed))
    by_variant = {r.experiment.variant: r.experiment for r in records}
    assert (
        by_variant["llm[glossary+stable_prefix]"].prompt_template
        == templates["llm[glossary+stable_prefix]"]
    )
    assert {r.experiment.run_id for r in records} == {run_dir.name}


def test_a_machine_variant_from_an_older_run_is_never_credited_to_the_llm() -> None:
    """A v0.2 manifest: `engine` is set, but no `machine` key and no `machine_translators`."""
    manifest = {
        "started_at": "2026-11-07T10:00:00+00:00",
        "dataset": "data/public/v0.2/test_set.jsonl",
        "dataset_sha256": "a" * 64,
        "items": 2,
        "llm_model": "anthropic/claude-sonnet-5-5",
        "variant_models": {"full": "anthropic/claude-sonnet-5-5"},
        "prompt_template": "translate.v1@8efe4b52",
        "feature_sets": {
            "google": {"engine": "machine", "domain": False, "glossary": False},
            "full": {"engine": "llm", "domain": True, "glossary": True},
        },
    }
    summary = {
        "pair": "en->th",
        "items": 1,
        "scored": 1,
        "l1_failed_items": 0,
        "gate_failures": {},
    }
    scorecard = {
        "weights": {"mqm": 0.5, "terminology": 0.3, "metric": 0.2},
        "critical_cap": 0.0,
        "summary": [{**summary, "variant": "google"}, {**summary, "variant": "full"}],
    }
    records = experiment_records(Path("runs/whatever"), manifest, scorecard)
    by_variant = {r.experiment.variant: r.experiment for r in records}
    assert by_variant["google"].machine == "google"
    assert by_variant["google"].model is None
    assert by_variant["google"].prompt_template is None
    assert by_variant["full"].model == "anthropic/claude-sonnet-5-5"
    assert by_variant["full"].run_id == "20261107T100000Z"


def test_target_locale_overrides_are_recorded_and_compared() -> None:
    records = experiment_records(ROUND_3, read_manifest(ROUND_3), load_scorecard(ROUND_3))
    assert {r.experiment.target_locales for r in records} == {"en=en-US"}
    en_gb = _record()
    en_us = _record(target_locales="en=en-US")
    assert changed_fields(en_gb.experiment, en_us.experiment) == ["target_locales"]


def _speed(pair: str = "en->th", **values: object) -> ExperimentSpeed:
    return ExperimentSpeed.model_validate(
        {"pair": pair, "translated": 10, "segments": 20, "timed": 10, **values}
    )


def test_the_speed_of_a_scored_run_is_recorded_per_variant_and_direction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch)
    score(run_dir, monkeypatch)
    manifest = read_manifest(run_dir)

    records = experiment_records(
        run_dir, manifest, load_scorecard(run_dir), run_speed(run_dir, manifest)
    )

    for record in records:
        assert record.experiment.concurrency == 1
        assert record.experiment.measured_on is not None
        assert "CPUs" in record.experiment.measured_on
        assert [s.pair for s in record.speed] == ["en->th", "th->en"]
        for speed in record.speed:
            assert speed.timed == speed.translated > 0
            assert speed.segment_ms_p50 is not None
            assert speed.translate_ms_per_segment is not None
            assert speed.model_calls_per_segment is not None
            assert speed.translation_cost_usd is not None


def test_a_run_without_speed_json_is_rebuilt_from_its_results_or_has_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch, modes="plain")
    manifest = read_manifest(run_dir)
    written = read_speed(run_dir)
    (run_dir / SPEED_FILE).unlink()

    assert run_speed(run_dir, manifest) == written
    (run_dir / "results.jsonl").unlink()
    assert run_speed(run_dir, manifest) is None


def test_records_without_speed_have_none() -> None:
    record = experiment_records(
        Path("run"),
        {
            "dataset": "set.jsonl",
            "dataset_sha256": "a" * 64,
            "items": 1,
            "feature_sets": {"plain": {"engine": "llm"}},
        },
        {
            "weights": {"mqm": 0.5, "terminology": 0.3, "metric": 0.2},
            "critical_cap": 0.0,
            "summary": [
                {
                    "variant": "plain",
                    "pair": "en->th",
                    "items": 1,
                    "scored": 1,
                    "l1_failed_items": 0,
                    "gate_failures": {},
                    "cost_usd": 0.5,
                }
            ],
        },
    )[0]

    assert record.speed == []
    assert record.experiment.concurrency is None
    assert record.experiment.measured_on is None
    assert record.scores[0].judge_cost_usd == 0.5  # the critic's cost, by its own name
    shown = render_show(record, record.model_copy(update={"speed": [_speed()]}))
    assert "| segment_ms_p50 | – | – |" in shown


def test_show_prints_speed_and_warns_when_the_conditions_differ() -> None:
    a = _record().model_copy(update={"speed": [_speed(segment_ms_p50=120.0)]})
    b = _record(run_id="run-b").model_copy(update={"speed": [_speed(segment_ms_p50=150.0)]})

    shown = render_show(a, b)

    assert "| segment_ms_p50 | 120.0 | 150.0 |" in shown
    assert "speed does not compare" not in shown
    slower = _record(run_id="run-c", concurrency=8).model_copy(update={"speed": [_speed()]})
    assert "speed does not compare" in render_show(a, slower)
    assert "| concurrency | – | 8 | **changed** |" in render_show(a, slower)


def test_list_shows_segment_time_and_cost_per_direction() -> None:
    score = ExperimentScore(
        pair="en->th",
        items=10,
        scored=10,
        l1_failed_items=0,
        gate_facts=0,
        gate_negation=0,
        gate_identifiers=0,
        gate_omission=0,
        gate_format=0,
        english_words=100,
        overall=90.0,
    )
    record = _record().model_copy(
        update={
            "scores": [score],
            "speed": [_speed(segment_ms_p50=120.0, cost_usd_per_1k_segments=1.25)],
        }
    )

    listed = render_list([record])

    assert listed.splitlines()[0].endswith("| Segment ms p50 | Cost / 1k segments |")
    assert listed.splitlines()[2].endswith("| 90.0 | 120.0 | 1.25 |")


def test_a_speed_row_becomes_a_record_row_with_its_stages() -> None:
    row = SpeedRow(
        variant="full",
        pair="th->en",
        items=3,
        translated=3,
        segments=6,
        timed=3,
        stage_ms_per_segment={"translate": 900.0, "check": 4.0},
        cost_usd=0.03,
        pricing=["configured", "provider"],
    )

    speed = ExperimentSpeed.from_row(row)

    assert speed.translate_ms_per_segment == 900.0
    assert speed.check_ms_per_segment == 4.0
    assert speed.refine_ms_per_segment is None
    assert speed.translation_cost_usd == 0.03
    assert speed.pricing == "configured,provider"
    assert SpeedReport(rows=[row]).rows[0] == row
