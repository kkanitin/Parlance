"""``parlance eval-naturalness``: pairwise "which reads more native" judge (PAR-218).

Pairs a run's outputs (B) item by item with another run's outputs or with the dataset
reference (A), as `eval-compare` pairs runs (PAR-202), and asks the naturalness judge
(`eval/naturalness.py`) which reads more native. Paid: one judge call per item and repeat.
"""

import sys
from pathlib import Path
from typing import Annotated, Any

import typer

from parlance.config import get_settings
from parlance.eval.dataset import EvalItem
from parlance.eval.experiments import recorded_run_id
from parlance.eval.naturalness import (
    DEFAULT_REPEATS,
    DEFAULT_VERSION,
    Direction,
    ItemNaturalness,
    Layout,
    NaturalnessJudge,
    NaturalnessReport,
    PairedItem,
    SideSpec,
    check_writable,
    flattened,
    judge_items,
    needs_judging,
    now,
    render_report,
    report_name,
    summarize,
    write_report,
    write_rows,
)
from parlance.eval.pattern_rate import pattern_rates, render_rates, write_rates
from parlance.eval.run_compare import RunMismatchError
from parlance.eval.runner import ItemResult
from parlance.eval.scoring_cli import fail, read_manifest, read_results, run_items
from parlance.eval.significance import DEFAULT_SEED, SignificanceConfig
from parlance.pipeline.factory import build_chat_model
from parlance.profiles import get_profile

GENRE_MAX_LENGTH = 64  # stored in the experiment record
SEED_MAX = 2**63 - 1  # experiment_naturalness.seed is a BigInteger


def _variant(results: list[ItemResult], variant: str | None, label: str) -> str:
    variants = list(dict.fromkeys(r.mode for r in results))
    if variant is None:
        if len(variants) != 1:
            raise RunMismatchError(
                f"{label} has {len(variants)} variants {variants}; choose one with --variant"
            )
        return variants[0]
    if variant not in variants:
        raise RunMismatchError(f"{label} has no variant {variant!r}; it has {variants}")
    return variant


def _direction(item: EvalItem, genre: str) -> Direction:
    return Direction(
        source_lang=item.source_lang,
        target_lang=item.target_lang,
        source_locale=item.source_locale or get_profile(item.source_lang).default_locale,
        target_locale=item.target_locale or get_profile(item.target_lang).default_locale,
        genre=genre,
    )


def paired_items(
    b_rows: list[ItemResult],
    a_texts: dict[str, str | None],
    items: dict[str, EvalItem],
    genre: str,
) -> list[PairedItem]:
    """B's rows paired with A's text for the same item (refused if the items differ)."""
    ids_a, ids_b = set(a_texts), {r.item_id for r in b_rows}
    if ids_a != ids_b:
        only = sorted(ids_a ^ ids_b)
        raise RunMismatchError(
            f"A and B have different items ({len(only)} differ, e.g. {only[:3]}); "
            "they cannot be paired"
        )
    return [
        PairedItem(
            item_id=row.item_id,
            pair=row.pair,
            source=row.source,
            a=a_texts[row.item_id],
            b=row.hypothesis,
            direction=_direction(items[row.item_id], genre),
        )
        for row in b_rows
    ]


def _side_a(
    run_b: Path,
    manifest_b: dict[str, Any],
    b_rows: list[ItemResult],
    side_b: SideSpec,
    against: Path | None,
    variant_a: str | None,
    pair: str | None = None,
) -> tuple[SideSpec, dict[str, str | None]]:
    """A's side and its text per item: the reference (``against`` None) or another run's,
    in ``pair`` only if one is given."""
    if against is None:
        if not any(r.reference.strip() for r in b_rows):
            raise RunMismatchError(
                f"{run_b}'s test set has no references (a forward round-trip set?); "
                "there is nothing to compare B with"
            )
        return SideSpec(), {r.item_id: r.reference for r in b_rows}
    manifest_a = read_manifest(against)
    if manifest_a["dataset_sha256"] != manifest_b["dataset_sha256"]:
        raise RunMismatchError(
            f"{against} and {run_b} ran on different test sets; they cannot be paired"
        )
    results_a = read_results(against)
    chosen_a = _variant(results_a, variant_a, str(against))
    side_a = SideSpec(run_id=recorded_run_id(against, manifest_a), variant=chosen_a)
    if side_a == side_b:
        raise RunMismatchError("A and B are the same run and variant")
    return side_a, {
        r.item_id: r.hypothesis
        for r in results_a
        if r.mode == chosen_a and (pair is None or r.pair == pair)
    }


def _check_writable(
    run_b: Path,
    variant: str,
    side_a: SideSpec,
    layout: Layout,
    *,
    pair: str | None,
    version: str,
) -> None:
    """Exit now if the paid judgements could not be written later."""
    try:
        check_writable(run_b, variant, side_a, layout, pair=pair, version=version)
    except OSError as exc:
        raise fail(f"cannot write the judgements in {run_b}: {exc}", code=2) from exc


def evaluate_naturalness(
    run_b: Annotated[
        Path, typer.Argument(exists=True, file_okay=False, help="The run judged (B).")
    ],
    genre: Annotated[
        str,
        typer.Option(
            help='What the text is, as a reader would name it, e.g. "song lyrics". It goes '
            "into the judge prompt."
        ),
    ],
    against: Annotated[
        Path | None,
        typer.Option(
            exists=True, file_okay=False, help="The run B is compared with (A), on the same set."
        ),
    ] = None,
    against_reference: Annotated[
        bool, typer.Option("--against-reference", help="Compare B with the dataset reference.")
    ] = False,
    pair: Annotated[
        str | None,
        typer.Option(
            help='Judge only this direction, e.g. "en->th" (default: every direction). Use it '
            "when the other direction's reference is not native text, so no call is spent on it."
        ),
    ] = None,
    variant: Annotated[str | None, typer.Option(help="Variant of both runs.")] = None,
    variant_a: Annotated[str | None, typer.Option(help="Variant of A (or --variant).")] = None,
    variant_b: Annotated[str | None, typer.Option(help="Variant of B (or --variant).")] = None,
    test_set: Annotated[
        Path | None,
        typer.Option("--set", dir_okay=False, help="B's test set, if not at its path."),
    ] = None,
    flatten_lines: Annotated[
        bool,
        typer.Option(
            "--flatten-lines",
            help="Put each text and the source on one line before judging, so layout (line "
            "breaks) cannot decide; a control when the sides are laid out differently.",
        ),
    ] = False,
    repeats: Annotated[
        int, typer.Option(min=1, help="Judge calls per item, averaged. Each is a paid call.")
    ] = DEFAULT_REPEATS,
    judge_model: Annotated[
        str | None,
        typer.Option(help="LiteLLM model of the judge (default: the critic model)."),
    ] = None,
    template_version: Annotated[str, typer.Option(help="naturalness.<version>.md")] = (
        DEFAULT_VERSION
    ),
    seed: Annotated[
        int,
        # numpy's generator needs a seed >= 0; the experiment record stores it as a BigInteger.
        typer.Option(min=0, max=SEED_MAX, help="Seed for the order and the statistics."),
    ] = DEFAULT_SEED,
    bootstrap_resamples: Annotated[int, typer.Option(min=1)] = 1000,
    permutation_trials: Annotated[int, typer.Option(min=1)] = 10000,
    concurrency: Annotated[int, typer.Option(min=1, help="Items judged at once.")] = 1,
    quiet: Annotated[bool, typer.Option("--quiet", help="No progress lines.")] = False,
) -> None:
    """Judge which of two texts reads more native, item by item: B against A.

    A is another run (--against, on the same test set and items) or the dataset reference
    (--against-reference). For each item the judge sees the source and both texts, in an
    order drawn from --seed, and picks the one that reads more like text written natively
    for --genre, or a tie; it says apart whether either text changed the meaning. Each item
    is judged --repeats times. Prints B's win rate per direction with its interval, the tie
    share and the position bias, and writes them (ids and numbers only, no text) to
    naturalness/ in B's run folder, where `experiments record` picks them up. Where the
    target language has a translationese pack, it also prints both sides' pattern hits per
    1,000 English-side words (offline; naturalness/patterns/, not recorded). Paid: one
    judge call per item and repeat; identical texts are a tie with no call.
    """
    if (against is None) == (not against_reference):
        raise fail("give exactly one of --against RUN or --against-reference", code=2)
    if not genre.strip() or len(genre) > GENRE_MAX_LENGTH:
        raise fail(f"--genre must be 1 to {GENRE_MAX_LENGTH} characters", code=2)
    manifest_b = read_manifest(run_b)
    results_b = read_results(run_b)
    try:
        chosen_b = _variant(results_b, variant_b or variant, str(run_b))
        b_rows = [r for r in results_b if r.mode == chosen_b]
        if pair is not None:
            pairs = sorted({r.pair for r in b_rows})
            if pair not in pairs:
                raise RunMismatchError(f"{run_b} has no pair {pair!r}; it has {pairs}")
            b_rows = [r for r in b_rows if r.pair == pair]
        side_b = SideSpec(run_id=recorded_run_id(run_b, manifest_b), variant=chosen_b)
        side_a, a_texts = _side_a(
            run_b, manifest_b, b_rows, side_b, against, variant_a or variant, pair
        )
        items = run_items(manifest_b, test_set)
        paired = paired_items(b_rows, a_texts, items, genre.strip())
        if flatten_lines:
            paired = [flattened(item) for item in paired]
    except RunMismatchError as exc:
        raise fail(str(exc), code=2) from exc

    layout: Layout = "flattened" if flatten_lines else "kept"
    _check_writable(run_b, chosen_b, side_a, layout, pair=pair, version=template_version)

    settings = get_settings()
    model = judge_model or settings.critic_model
    judge = NaturalnessJudge(
        build_chat_model(settings, model), settings.prompt_templates, template_version
    )
    calls = repeats * sum(1 for p in paired if needs_judging(p))
    typer.echo(
        f"Judging {side_b.label} (B) against {side_a.label} (A): {len(paired)} items, "
        f"up to {calls} paid calls to {model}.",
        err=True,
    )
    total, done = len(paired), 0

    def progress(row: ItemNaturalness) -> None:
        nonlocal done
        done += 1
        if not quiet:
            status = (
                f"B {row.b_wins} / A {row.a_wins} / tie {row.ties}"
                if row.judged
                else row.reason or "not judged"
            )
            print(f"[{done}/{total}] {row.item_id} {status}", file=sys.stderr)

    rows = judge_items(
        judge, paired, repeats=repeats, seed=seed, concurrency=concurrency, on_progress=progress
    )
    # The paid judgements, kept first.
    write_rows(run_b, chosen_b, side_a, layout, rows, pair=pair, version=template_version)
    config = SignificanceConfig(
        bootstrap_resamples=bootstrap_resamples, permutation_trials=permutation_trials, seed=seed
    )
    report = NaturalnessReport(
        a=side_a,
        b=side_b,
        dataset_sha256=manifest_b["dataset_sha256"],
        genre=genre.strip(),
        layout=layout,
        pair=pair,
        judge_model=model,
        judge_template=judge.template_id,
        repeats=repeats,
        seed=seed,
        significance=config.to_manifest(),
        created_at=now(),
        summaries=summarize(rows, config),
    )
    path = write_report(run_b, report, version=template_version)
    typer.echo("\n".join(render_report(report)))
    # Offline and free: the pack's pattern hits on both sides, where the target has a pack.
    rates = pattern_rates(paired, items)
    typer.echo("\n".join(render_rates(rates)))
    write_rates(run_b, report_name(chosen_b, side_a, layout, pair), rates)
    costs = [s.cost_usd for s in report.summaries if s.cost_usd is not None]
    typer.echo(f"\nJudge cost: {f'${sum(costs):.2f}' if costs else 'unknown'}. Wrote {path}")
