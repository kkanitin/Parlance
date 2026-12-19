"""Judge calibration against a bilingual reviewer (PAR-205): offline, no model call."""

import csv
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parlance import cli
from parlance.eval.dataset import EvalItem
from parlance.eval.judge_calibration import (
    SHEET_COLUMNS,
    CalibrationError,
    CalibrationSample,
    ReviewerError,
    SampledSegment,
    SegmentGrade,
    Severity,
    build_sample,
    calibration_report,
    cohen_kappa,
    judge_worst_severity,
    parse_errors,
    read_grades,
    render_report,
    reviewer_mqm,
    sample_segments,
    spearman,
    wilson_interval,
    write_sheet,
)
from parlance.eval.runner import ItemResult
from parlance.eval.scorecard import ItemScores
from parlance.models import TermReport
from tests.eval_runs import eval_run, score

WEIGHTS = {"minor": 1.0, "major": 5.0, "critical": 25.0}
VARIANTS = ("full", "google", "deepl", "plain")


def _score(item: int, pair: str, variant: str, mqm: float = 90.0) -> ItemScores:
    return ItemScores(
        item_id=f"item-{item:02d}-{pair.replace('->', '-')}",
        variant=variant,
        pair=pair,
        doc_id="doc",
        source_words=10,
        english_words=10,
        mqm=mqm,
        mqm_errors={"minor": 1.0, "major": 0.0, "critical": 0.0},
        repeats=3,
    )


def _result(row: ItemScores, hypothesis: str | None = "a translated sentence") -> ItemResult:
    return ItemResult(
        item_id=row.item_id,
        mode=row.variant,
        pair=row.pair,
        doc_id=row.doc_id,
        origin="public",
        source="source",
        reference="reference",
        hypothesis=hypothesis,
        expected_terms=TermReport(),
        result=None,
    )


def _run(items: int = 20) -> tuple[list[ItemScores], list[ItemResult]]:
    scores = [
        _score(n, pair, variant)
        for pair in ("en->th", "th->en")
        for variant in VARIANTS
        for n in range(items)
    ]
    return scores, [_result(row) for row in scores]


# --- Sampling ---------------------------------------------------------------------------


def test_the_sample_has_the_focus_and_other_variants_per_direction() -> None:
    scores, results = _run()
    drawn = sample_segments(scores, results, seed=7)
    assert len(drawn) == 30
    for pair in ("en->th", "th->en"):
        rows = [row for row, _ in drawn if row.pair == pair]
        variants = [row.variant for row in rows]
        assert variants.count("full") == 10
        # 5 others over 3 variants: 2, 2 and 1.
        assert sorted(variants.count(v) for v in ("google", "deepl", "plain")) == [1, 2, 2]
        assert len({row.item_id for row in rows}) == 15  # never the same item twice
    # Grouped by direction: en→th first.
    assert [row.pair for row, _ in drawn] == ["en->th"] * 15 + ["th->en"] * 15


def test_the_same_seed_gives_the_same_sample_and_another_seed_another() -> None:
    scores, results = _run()

    def keys(seed: int) -> list[tuple[str, str]]:
        return [(r.item_id, r.variant) for r, _ in sample_segments(scores, results, seed=seed)]

    assert keys(7) == keys(7)
    assert keys(7) != keys(8)


def test_outputs_without_a_judge_score_or_a_translation_are_not_drawn() -> None:
    scores, results = _run()
    unscored = [s.model_copy(update={"mqm": None}) for s in scores[:2]]
    scores = unscored + scores[2:]
    results[2] = _result(scores[2], hypothesis=None)
    drawn = sample_segments(scores, results, seed=1, focus_per_direction=9)
    drawn_keys = {(r.item_id, r.variant) for r, _ in drawn}
    for row in scores[:3]:
        assert (row.item_id, row.variant) not in drawn_keys


def test_a_run_the_judge_never_scored_is_refused() -> None:
    scores, results = _run()
    unjudged = [s.model_copy(update={"mqm": None}) for s in scores]  # eval-score --no-critic
    with pytest.raises(CalibrationError, match=r"en->th: the judge scored no output"):
        sample_segments(unjudged, results)
    with pytest.raises(CalibrationError, match="no scored output"):
        sample_segments([], [])


def test_a_direction_the_judge_never_scored_is_refused() -> None:
    scores, results = _run()
    scores = [s.model_copy(update={"mqm": None}) if s.pair == "th->en" else s for s in scores]
    with pytest.raises(CalibrationError, match=r"th->en: the judge scored no output"):
        sample_segments(scores, results)


def test_too_few_focus_outputs_is_an_error() -> None:
    scores, results = _run(items=5)
    with pytest.raises(CalibrationError, match="5 scored 'full' outputs, 10 wanted"):
        sample_segments(scores, results)


def test_the_committed_sample_counts_words_as_the_mqm_layer_does() -> None:
    scores, results = _run()
    drawn = sample_segments(scores, results, seed=7, focus_per_direction=1, others_per_direction=0)
    sample = _build(drawn)
    assert [s.segment for s in sample.segments] == ["s01", "s02"]
    assert {s.target_words for s in sample.segments} == {3}  # "a translated sentence"
    assert sample.segments[0].judge_errors == {"minor": 1.0, "major": 0.0, "critical": 0.0}
    assert {s.doc_id for s in sample.segments} == {"doc"}
    assert "translated" not in sample.model_dump_json()  # ids and numbers only


def test_a_sample_from_before_doc_id_and_locale_were_recorded_still_loads() -> None:
    segment = {
        "segment": "s01",
        "item_id": "i",
        "variant": "full",
        "pair": "en->th",
        "target_words": 3,
        "judge_mqm": 90.0,
        "judge_errors": {"minor": 1.0},
        "judge_repeats": 3,
    }
    loaded = SampledSegment.model_validate(segment)
    assert loaded.doc_id is None
    assert loaded.target_locale is None


def _build(
    drawn: list[tuple[ItemScores, ItemResult]],
    seed: int = 7,
    items: dict[str, EvalItem] | None = None,
) -> CalibrationSample:
    return build_sample(
        drawn,
        items=items,
        run="20261128T030631Z",
        dataset="test_set.tuning.jsonl",
        dataset_version="oic-insurance-acts@0.3",
        dataset_sha256="a" * 64,
        critic_model="anthropic/claude-opus-5-5",
        critique_template="critique.v2@675b0386",
        mqm_severity_weights=WEIGHTS,
        seed=seed,
        focus_variant="full",
        focus_per_direction=10,
        others_per_direction=5,
    )


# --- The reviewer's sheet ---------------------------------------------------------------


def test_errors_are_read_in_the_judges_categories_and_severities() -> None:
    assert parse_errors("none") == []
    assert parse_errors(" Accuracy/Major ; fluency/minor/translationese; ") == [
        ReviewerError(category="accuracy", severity="major"),
        ReviewerError(category="fluency", severity="minor", subtype="translationese"),
    ]


@pytest.mark.parametrize(
    ("cell", "message"),
    [
        ("grammar/minor", "category must be one of"),
        ("fluency/severe", "severity must be one of"),
        ("accuracy/minor/translationese", "translationese is a fluency or style error"),
        ("style/minor/literal", "the only subtype"),
        ("accuracy", "is not category/severity"),
        (";", "write 'none'"),
    ],
)
def test_a_malformed_error_is_refused(cell: str, message: str) -> None:
    with pytest.raises(CalibrationError, match=message):
        parse_errors(cell)


def _segments(n: int = 4) -> CalibrationSample:
    segments = [
        SampledSegment(
            segment=f"s{i:02d}",
            item_id=f"item-{i}",
            variant="full" if i % 2 else "google",
            pair="en->th" if i <= n // 2 else "th->en",
            doc_id=f"doc-{i}",
            target_words=20,
            judge_mqm=100.0 - i,
            judge_errors={"minor": 1.0, "major": 0.0, "critical": 0.0},
            judge_repeats=3,
        )
        for i in range(1, n + 1)
    ]
    return _build([]).model_copy(update={"segments": segments})


def _sheet(
    path: Path,
    rows: list[dict[str, str]],
    sample: CalibrationSample | None = None,
    columns: tuple[str, ...] = SHEET_COLUMNS,
) -> Path:
    """A sheet of ``rows``; with ``sample``, each row's direction and doc_id as written."""
    by_segment = {segment.segment: segment for segment in (sample.segments if sample else [])}
    filled = []
    for row in rows:
        segment = by_segment.get(row.get("segment", ""))
        defaults = {}
        if segment is not None:
            defaults["direction"] = segment.pair.replace("->", "→")
            if segment.doc_id is not None:
                defaults["doc_id"] = segment.doc_id
        filled.append({k: v for k, v in {**defaults, **row}.items() if k in columns})
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(columns))
        writer.writeheader()
        writer.writerows(filled)
    return path


def test_a_graded_sheet_becomes_grades_without_text(tmp_path: Path) -> None:
    sheet = _sheet(
        tmp_path / "sheet.csv",
        [
            {"segment": "s02", "errors": "none", "accept": "yes", "translation": "ข้อความ"},
            {"segment": "s01", "errors": "accuracy/major", "accept": "no", "comment": "x"},
        ],
        _segments(2),
    )
    sample = _segments(2)
    grades = read_grades(sheet, sample, reviewer="Reviewer A", reviewed_on="2026-12-07")
    assert [g.segment for g in grades] == ["s01", "s02"]  # sample order
    assert grades[0].errors == [ReviewerError(category="accuracy", severity="major")]
    assert grades[0].item_id == "item-1"
    assert grades[0].variant == "full"
    assert not grades[0].accept
    assert grades[1].accept
    assert "ข้อความ" not in "".join(g.model_dump_json() for g in grades)


def test_a_direction_can_have_its_own_reviewer(tmp_path: Path) -> None:
    sheet = _sheet(
        tmp_path / "sheet.csv",
        [
            {"segment": "s01", "errors": "none", "accept": "yes"},
            {"segment": "s02", "errors": "none", "accept": "yes"},
        ],
        _segments(2),
    )
    grades = read_grades(
        sheet,
        _segments(2),
        reviewer="Reviewer A",
        reviewed_on="2026-12-07",
        reviewer_by_pair={"th->en": "Model B"},
    )
    assert {g.pair: g.reviewer for g in grades} == {"en->th": "Reviewer A", "th->en": "Model B"}


def test_a_reviewer_for_a_direction_not_in_the_sample_is_refused(tmp_path: Path) -> None:
    sheet = _sheet(tmp_path / "sheet.csv", [])
    with pytest.raises(CalibrationError, match="ja->en"):
        read_grades(
            sheet,
            _segments(2),
            reviewer="A",
            reviewed_on="2026-12-07",
            reviewer_by_pair={"ja->en": "B"},
        )


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ([{"segment": "s01", "errors": "none", "accept": "yes"}], "not graded: s02"),
        (
            [
                {"segment": "s01", "errors": "none", "accept": "yes"},
                {"segment": "s02", "errors": "", "accept": "yes"},
            ],
            "fill both",
        ),
        (
            [
                {"segment": "s01", "errors": "none", "accept": "yes"},
                {"segment": "s01", "errors": "none", "accept": "yes"},
            ],
            "graded twice",
        ),
        ([{"segment": "s09", "errors": "none", "accept": "yes"}], "not a segment"),
        ([{"segment": "s01", "errors": "none", "accept": "maybe"}], "yes or no"),
        ([{"segment": "s01", "errors": "fluency", "accept": "no"}], r"sheet.csv:2 \(s01\)"),
    ],
)
def test_an_incomplete_or_wrong_sheet_is_refused(
    tmp_path: Path, rows: list[dict[str, str]], message: str
) -> None:
    sheet = _sheet(tmp_path / "sheet.csv", rows, _segments(2))
    with pytest.raises(CalibrationError, match=message):
        read_grades(sheet, _segments(2), reviewer="A", reviewed_on="2026-12-07")


@pytest.mark.parametrize(
    ("cell", "message"),
    [
        ({"direction": "th→en"}, r"sheet.csv:2 \(s01\): direction 'th→en'.*en→th"),
        ({"direction": ""}, "direction ''"),
        ({"doc_id": "doc-9"}, r"sheet.csv:2 \(s01\): doc_id 'doc-9'.*doc-1"),
    ],
)
def test_a_row_of_another_draw_is_refused(
    tmp_path: Path, cell: dict[str, str], message: str
) -> None:
    sample = _segments(2)
    rows = [
        {"segment": "s01", "errors": "none", "accept": "yes", **cell},
        {"segment": "s02", "errors": "none", "accept": "yes"},
    ]
    sheet = _sheet(tmp_path / "sheet.csv", rows, sample)
    with pytest.raises(CalibrationError, match=message):
        read_grades(sheet, sample, reviewer="A", reviewed_on="2026-12-07")


def test_the_direction_may_be_written_with_an_ascii_arrow(tmp_path: Path) -> None:
    sample = _segments(2)
    rows = [
        {"segment": "s01", "errors": "none", "accept": "yes", "direction": " en->th "},
        {"segment": "s02", "errors": "none", "accept": "yes"},
    ]
    sheet = _sheet(tmp_path / "sheet.csv", rows, sample)
    assert len(read_grades(sheet, sample, reviewer="A", reviewed_on="2026-12-07")) == 2


def test_a_sheet_without_the_locale_column_or_a_sample_without_doc_ids_is_read(
    tmp_path: Path,
) -> None:
    # The PAR-205 sheet was drawn before target_locale and doc_id were recorded.
    old_columns = tuple(column for column in SHEET_COLUMNS if column != "target_locale")
    sample = _segments(2)
    old_sample = sample.model_copy(
        update={"segments": [s.model_copy(update={"doc_id": None}) for s in sample.segments]}
    )
    rows = [
        {"segment": s.segment, "errors": "none", "accept": "yes", "doc_id": "anything"}
        for s in sample.segments
    ]
    sheet = _sheet(tmp_path / "sheet.csv", rows, old_sample, columns=old_columns)
    grades = read_grades(sheet, old_sample, reviewer="A", reviewed_on="2026-12-07")
    assert [g.segment for g in grades] == ["s01", "s02"]
    bare = _sheet(
        tmp_path / "bare.csv",
        [{"segment": s.segment, "errors": "none", "accept": "yes"} for s in sample.segments],
        columns=("segment", "errors", "accept"),
    )
    assert len(read_grades(bare, sample, reviewer="A", reviewed_on="2026-12-07")) == 2


def _item(row: ItemScores, **update: str) -> EvalItem:
    source_lang, target_lang = row.pair.split("->")
    return EvalItem.model_validate(
        {
            "id": row.item_id,
            "source_lang": source_lang,
            "target_lang": target_lang,
            "domain": "insurance",
            "doc_id": row.doc_id,
            "source": "a source sentence",
            "reference": "reference",
            "origin": "public",
            **update,
        }
    )


def test_the_sheet_shows_the_target_locale_and_never_starts_a_cell_with_a_formula(
    tmp_path: Path,
) -> None:
    th_row = _score(1, "en->th", "full").model_copy(update={"doc_id": "-doc"})
    en_row = _score(2, "th->en", "full")
    results = [_result(th_row, hypothesis="@SUM(A1)"), _result(en_row, hypothesis="plain")]
    items = {
        th_row.item_id: _item(th_row, source='=HYPERLINK("http://x")', context_before="+1 more"),
        en_row.item_id: _item(en_row, source="-\tlist item", target_locale="en-US"),
    }
    sample = _build(list(zip([th_row, en_row], results, strict=True)), items=items)
    assert [s.target_locale for s in sample.segments] == ["th-TH", "en-US"]
    sheet = tmp_path / "sheet.csv"
    write_sheet(sample, results, items, sheet)
    with sheet.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert [row["target_locale"] for row in rows] == ["th-TH", "en-US"]
    assert rows[0]["doc_id"] == "'-doc"
    assert rows[0]["source"] == '\'=HYPERLINK("http://x")'
    assert rows[0]["context_before"] == "'+1 more"
    assert rows[0]["translation"] == "'@SUM(A1)"
    assert rows[1]["source"] == "'-\tlist item"
    assert rows[1]["translation"] == "plain"
    assert rows[1]["doc_id"] == "doc"
    # The apostrophe added to doc_id is taken off again when the graded sheet is read.
    for row in rows:
        row.update(errors="none", accept="yes")
    _sheet(sheet, rows)
    grades = read_grades(sheet, sample, reviewer="A", reviewed_on="2026-12-07")
    assert [g.segment for g in grades] == ["s01", "s02"]


# --- Statistics -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("errors", "worst"),
    [
        ({}, "none"),
        ({"minor": 0.33}, "none"),
        ({"minor": 0.67}, "minor"),
        ({"minor": 2.0, "major": 0.33}, "minor"),  # a major in 1 of 3 repeats
        ({"major": 0.67}, "major"),
        ({"major": 0.33, "critical": 0.33}, "major"),  # serious in 2 of 3 repeats
        ({"critical": 0.67}, "critical"),
    ],
)
def test_the_judges_worst_severity_needs_half_the_repeats(
    errors: dict[str, float], worst: str
) -> None:
    assert judge_worst_severity(errors) == worst


def test_reviewer_mqm_uses_the_judges_formula() -> None:
    grade = SegmentGrade(
        segment="s01",
        item_id="i",
        variant="full",
        pair="en->th",
        errors=[
            ReviewerError(category="accuracy", severity="major"),
            ReviewerError(category="fluency", severity="minor"),
        ],
        accept=False,
        reviewer="A",
        reviewed_on="2026-12-07",
    )
    assert reviewer_mqm(grade, 20, WEIGHTS) == pytest.approx(70.0)  # 100 - 6 x 100 / 20
    assert reviewer_mqm(grade, 0, WEIGHTS) is None


def test_spearman_ranks_ties_by_their_mean() -> None:
    assert spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    # Ranks [1, 2.5, 2.5, 4] vs [1, 3, 2, 4]: Pearson on ranks is 4.5 / sqrt(4.5 x 5).
    assert spearman([1, 2, 2, 3], [1, 3, 2, 4]) == pytest.approx(4.5 / (4.5 * 5) ** 0.5)
    assert spearman([1, 1, 1], [1, 2, 3]) is None


def test_kappa_unweighted_and_quadratic() -> None:
    assert cohen_kappa([("none", "none"), ("major", "major")]) == pytest.approx(1.0)
    assert cohen_kappa([("none", "none"), ("none", "none")]) is None
    pairs: list[tuple[Severity, Severity]] = [
        ("none", "none"),
        ("none", "minor"),
        ("major", "major"),
        ("major", "critical"),
    ]
    # Observed 0.5, chance 0.25 → 0.333.
    assert cohen_kappa(pairs) == pytest.approx(1 / 3)
    # One-step disagreements cost 1/9 each under quadratic weights: higher than unweighted.
    weighted = cohen_kappa(pairs, weighted=True)
    assert weighted is not None
    assert weighted > 1 / 3


def test_wilson_interval_matches_the_textbook_value() -> None:
    low, high = wilson_interval(8, 10)
    assert (round(low, 3), round(high, 3)) == (0.490, 0.943)
    assert wilson_interval(10, 10)[1] == pytest.approx(1.0)


def _grade(
    segment: SampledSegment,
    errors: str,
    accept: bool,
    reviewer: str = "Reviewer A",
    reviewed_on: str = "2026-12-07",
) -> SegmentGrade:
    return SegmentGrade(
        segment=segment.segment,
        item_id=segment.item_id,
        variant=segment.variant,
        pair=segment.pair,
        errors=parse_errors(errors),
        accept=accept,
        reviewer=reviewer,
        reviewed_on=reviewed_on,
    )


def test_the_report_gives_agreement_and_the_no_edits_rate() -> None:
    sample = _segments(4)
    s1, s2, s3, s4 = sample.segments
    sample.segments[2] = s3.model_copy(update={"judge_errors": {"major": 1.0}})
    grades = [
        _grade(s1, "none", True),
        _grade(s2, "fluency/minor", True),
        _grade(s3, "accuracy/major", False),
        _grade(s4, "accuracy/critical", True),  # accepted but critical: flagged
    ]
    report = calibration_report(sample, grades, resamples=200)
    everything = report.agreement["all"]
    assert everything.segments == 4
    assert everything.judge_serious == 1
    assert everything.reviewer_serious == 2
    assert everything.both_serious == 1
    assert everything.precision == pytest.approx(1.0)
    assert everything.recall == pytest.approx(0.5)
    assert everything.severity_pairs == {
        "major/major": 1,
        "minor/critical": 1,
        "minor/minor": 1,
        "minor/none": 1,
    }
    assert report.agreement["en->th"].segments == 2
    assert report.agreement["th->en"].precision == pytest.approx(1.0)
    # s1 and s3 are the `full` outputs (odd numbers), one per direction.
    assert report.no_edits["full en->th"].accepted == 1
    assert report.no_edits["full th->en"].accepted == 0
    assert report.no_edits["full all"].segments == 2
    assert report.no_edits["all en->th"].rate == pytest.approx(1.0)
    assert report.accepted_with_serious_errors == ["s04"]
    text = render_report(report)
    assert "| en→th | 2 |" in text
    assert "s04" in text


def test_the_report_names_the_reviewer_of_each_direction() -> None:
    sample = _segments(4)
    grades = [
        _grade(segment, "none", True, reviewer="Model B" if segment.pair == "th->en" else "A")
        for segment in sample.segments
    ]
    report = calibration_report(sample, grades, resamples=200)
    assert report.reviewers == {"en->th": "A", "th->en": "Model B"}
    text = render_report(report)
    assert "en→th: A" in text
    assert "th→en: Model B" in text
    assert "mixes reviewers" in text


def test_one_reviewer_is_named_once() -> None:
    sample = _segments(4)
    report = calibration_report(
        sample, [_grade(s, "none", True) for s in sample.segments], resamples=200
    )
    assert report.reviewers == {"en->th": "Reviewer A", "th->en": "Reviewer A"}
    text = render_report(report)
    assert text.startswith("Reviewer Reviewer A, 2026-12-07.")
    assert "mixes reviewers" not in text


@pytest.mark.parametrize(
    ("second", "message"),
    [
        ({"reviewer": "B"}, "one reviewer per direction"),
        ({"reviewed_on": "2026-12-08"}, "one date"),
    ],
)
def test_the_report_refuses_two_reviewers_or_dates_in_a_direction(
    second: dict[str, str], message: str
) -> None:
    sample = _segments(4)
    s1, s2, s3, s4 = sample.segments
    grades = [_grade(s1, "none", True), _grade(s2, "none", True, **second)]
    grades += [_grade(s3, "none", True), _grade(s4, "none", True)]
    with pytest.raises(CalibrationError, match=message):
        calibration_report(sample, grades)


def test_the_report_refuses_grades_of_another_sample() -> None:
    sample = _segments(4)
    grades = [_grade(segment, "none", True) for segment in sample.segments[:3]]
    with pytest.raises(CalibrationError, match="not for the segments"):
        calibration_report(sample, grades)
    twice = [_grade(segment, "none", True) for segment in sample.segments]
    with pytest.raises(CalibrationError, match="not for the segments"):
        calibration_report(sample, [*twice, twice[0]])


@pytest.mark.parametrize("field", ["item_id", "variant", "pair"])
def test_the_report_refuses_a_grade_of_another_output_under_the_same_name(field: str) -> None:
    # Same segment names, another draw: s02 was another output when it was graded.
    sample = _segments(4)
    grades = [_grade(segment, "none", True) for segment in sample.segments]
    grades[1] = grades[1].model_copy(update={field: "other"})
    with pytest.raises(CalibrationError, match=r"s02: graded as .*other"):
        calibration_report(sample, grades)


# --- Command line -----------------------------------------------------------------------


def test_sample_import_and_report_round_trip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path / "runs", monkeypatch)
    score(run_dir, monkeypatch)
    results_dir = tmp_path / "results"
    sheet = tmp_path / "sheet.csv"
    runner = CliRunner()
    sampled = runner.invoke(
        cli.app,
        [
            "judge-calibration", "sample", str(run_dir), str(results_dir),
            "--sheet", str(sheet), "--focus-variant", "glossary",
            "--focus-per-direction", "2", "--others-per-direction", "1",
        ],
    )  # fmt: skip
    assert sampled.exit_code == 0, sampled.output
    sample = json.loads((results_dir / "sample.json").read_text(encoding="utf-8"))
    assert len(sample["segments"]) == 6
    assert sample["seed"] == 20261206
    with sheet.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert list(rows[0]) == list(SHEET_COLUMNS)
    assert all(row["translation"] and not row["errors"] for row in rows)
    # Blind: no variant, reference or judge score on the sheet.
    assert not {"variant", "reference", "mqm"} & set(rows[0])

    for number, row in enumerate(rows):
        row["errors"] = "none" if number % 2 else "accuracy/major"
        row["accept"] = "yes" if number % 2 else "no"
    _sheet(sheet, rows)
    imported = runner.invoke(
        cli.app,
        [
            "judge-calibration", "import", str(sheet), str(results_dir),
            "--reviewer", "Reviewer A", "--date", "2026-12-07",
        ],
    )  # fmt: skip
    assert imported.exit_code == 0, imported.output
    assert "Imported 6 grades (3 accepted with no edits)" in imported.output
    assert "warning" not in imported.output
    grades = (results_dir / "annotations.jsonl").read_text(encoding="utf-8")
    assert all(row["translation"] not in grades for row in rows)

    reported = runner.invoke(
        cli.app, ["judge-calibration", "report", str(results_dir), "--resamples", "100"]
    )
    assert reported.exit_code == 0, reported.output
    assert "Reviewer A, 2026-12-07." in reported.output
    report = json.loads((results_dir / "report.json").read_text(encoding="utf-8"))
    assert report["agreement"]["all"]["segments"] == 6
    assert report["no_edits"]["glossary all"]["segments"] == 4


def _graded_results(tmp_path: Path) -> tuple[Path, Path]:
    """A results folder with a 4-segment sample, and its fully graded sheet."""
    sample = _segments(4)
    results_dir = tmp_path / "results"
    results_dir.mkdir()
    (results_dir / "sample.json").write_text(sample.model_dump_json(), encoding="utf-8")
    sheet = _sheet(
        tmp_path / "sheet.csv",
        [{"segment": s.segment, "errors": "none", "accept": "yes"} for s in sample.segments],
        sample,
    )
    return sheet, results_dir


def test_import_takes_a_reviewer_for_one_direction(tmp_path: Path) -> None:
    sheet, results_dir = _graded_results(tmp_path)
    result = CliRunner().invoke(
        cli.app,
        [
            "judge-calibration", "import", str(sheet), str(results_dir),
            "--reviewer", "Reviewer A", "--date", "2026-12-19",
            "--pair-reviewer", "th→en=claude-opus-5-5 (LLM)",
        ],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    lines = (results_dir / "annotations.jsonl").read_text(encoding="utf-8").splitlines()
    by_pair = {json.loads(line)["pair"]: json.loads(line)["reviewer"] for line in lines}
    assert by_pair == {"en->th": "Reviewer A", "th->en": "claude-opus-5-5 (LLM)"}
    assert "th->en: claude-opus-5-5 (LLM)" in result.output


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("th->en", "PAIR=REVIEWER"),
        ("th->en=", "PAIR=REVIEWER"),
        ("ja->en=B", "ja->en"),
    ],
)
def test_import_refuses_a_bad_pair_reviewer(tmp_path: Path, value: str, message: str) -> None:
    sheet, results_dir = _graded_results(tmp_path)
    result = CliRunner().invoke(
        cli.app,
        [
            "judge-calibration", "import", str(sheet), str(results_dir),
            "--reviewer", "A", "--date", "2026-12-19", "--pair-reviewer", value,
        ],
    )  # fmt: skip
    assert result.exit_code == 1
    assert message in result.output
    assert not (results_dir / "annotations.jsonl").exists()


def test_import_refuses_a_bad_date(tmp_path: Path) -> None:
    (tmp_path / "sheet.csv").write_text("segment,errors,accept\n", encoding="utf-8")
    result = CliRunner().invoke(
        cli.app,
        [
            "judge-calibration", "import", str(tmp_path / "sheet.csv"), str(tmp_path),
            "--reviewer", "A", "--date", "7 Dec",
        ],
    )  # fmt: skip
    assert result.exit_code == 1
    assert "--date must be YYYY-MM-DD" in result.output


def test_sample_refuses_to_replace_a_sample_or_a_sheet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path / "runs", monkeypatch)
    score(run_dir, monkeypatch)
    args = [
        "judge-calibration", "sample", str(run_dir), str(tmp_path / "results"),
        "--focus-variant", "glossary", "--focus-per-direction", "2",
        "--others-per-direction", "1",
    ]  # fmt: skip
    runner = CliRunner()
    assert runner.invoke(cli.app, args).exit_code == 0
    sheet = run_dir / "judge-calibration-sheet.csv"
    sheet.write_text("graded", encoding="utf-8")
    again = runner.invoke(cli.app, args)
    assert again.exit_code == 1
    assert "already exist" in again.output
    assert sheet.read_text(encoding="utf-8") == "graded"
    assert runner.invoke(cli.app, [*args, "--force"]).exit_code == 0
    assert sheet.read_text(encoding="utf-8-sig").startswith("segment,")


@pytest.mark.parametrize("graded", ["annotations.jsonl", "report.json"])
def test_sample_never_replaces_a_sample_with_grades(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, graded: str
) -> None:
    run_dir = eval_run(tmp_path / "runs", monkeypatch)
    score(run_dir, monkeypatch)
    results_dir = tmp_path / "results"
    args = [
        "judge-calibration", "sample", str(run_dir), str(results_dir),
        "--focus-variant", "glossary", "--focus-per-direction", "2",
        "--others-per-direction", "1",
    ]  # fmt: skip
    runner = CliRunner()
    assert runner.invoke(cli.app, args).exit_code == 0
    drawn = (results_dir / "sample.json").read_text(encoding="utf-8")
    (results_dir / graded).write_text("{}", encoding="utf-8")
    forced = runner.invoke(cli.app, [*args, "--seed", "1", "--force"])
    assert forced.exit_code == 1
    assert graded in forced.output
    assert "delete" in forced.output
    assert (results_dir / "sample.json").read_text(encoding="utf-8") == drawn
    # Nor beside grades whose sample.json is gone.
    (results_dir / "sample.json").unlink()
    (run_dir / "judge-calibration-sheet.csv").unlink()
    assert runner.invoke(cli.app, args).exit_code == 1
    assert not (results_dir / "sample.json").exists()


def test_sample_shows_the_target_locale_the_run_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = eval_run(tmp_path / "runs", monkeypatch, extra=("--target-locale", "en-US"))
    score(run_dir, monkeypatch)
    results_dir = tmp_path / "results"
    sheet = tmp_path / "sheet.csv"
    result = CliRunner().invoke(
        cli.app,
        [
            "judge-calibration", "sample", str(run_dir), str(results_dir),
            "--sheet", str(sheet), "--focus-variant", "glossary",
            "--focus-per-direction", "2", "--others-per-direction", "1",
        ],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    with sheet.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    locales = {(row["direction"], row["target_locale"]) for row in rows}
    assert locales == {("en→th", "th-TH"), ("th→en", "en-US")}
    sample = CalibrationSample.model_validate_json(
        (results_dir / "sample.json").read_text(encoding="utf-8")
    )
    assert {(s.pair, s.target_locale) for s in sample.segments} == {
        ("en->th", "th-TH"),
        ("th->en", "en-US"),
    }


def test_import_warns_on_grades_that_contradict_themselves(tmp_path: Path) -> None:
    sample = _segments(2)
    results_dir = tmp_path / "results"
    results_dir.mkdir()
    (results_dir / "sample.json").write_text(sample.model_dump_json(), encoding="utf-8")
    sheet = _sheet(
        tmp_path / "sheet.csv",
        [
            {"segment": "s01", "errors": "accuracy/critical", "accept": "yes"},
            {"segment": "s02", "errors": "none", "accept": "no"},
        ],
        sample,
    )
    result = CliRunner().invoke(
        cli.app,
        [
            "judge-calibration", "import", str(sheet), str(results_dir),
            "--reviewer", "A", "--date", "2026-12-07",
        ],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    assert "major or critical error: s01" in result.output
    assert "graded with no error: s02" in result.output
