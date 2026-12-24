"""``parlance eval``, ``eval-write-back`` and ``eval-flagging``: run and read eval runs."""

import json
import platform
import subprocess
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from importlib.metadata import version as package_version
from pathlib import Path
from typing import Annotated, Any

import typer

from parlance import __version__
from parlance.cli_common import (
    FeaturesHelp,
    GenreOption,
    GlossaryCsvOption,
    MemoryFileOption,
    QualityEstimateOption,
    build_memory_or_exit,
    build_or_exit,
    flushing_traces,
    genre_notes,
    new_run_dir,
    parse_feature_set,
    run_id,
)
from parlance.config import PROJECT_ROOT, Settings, get_settings
from parlance.corpus.manifest import load_manifest
from parlance.corpus.subset import subset_info
from parlance.eval.consistency import consistency_rows
from parlance.eval.dataset import (
    DatasetError,
    EvalItem,
    dataset_sha256,
    label_problems,
    load_dataset,
    parse_locales,
    with_target_locales,
)
from parlance.eval.document_state import (
    DocumentFeatureError,
    EvalDocuments,
    check_window_allowed,
    needs_documents,
)
from parlance.eval.flagging import (
    BAD_CHRF_BELOW,
    DEFAULT_TARGET_RECALL,
    DEFAULT_THRESHOLDS,
    flagging_rows,
    held_out_rows,
    quality_coverage,
    render_flagging,
)
from parlance.eval.progress import ProgressReporter
from parlance.eval.report import write_run
from parlance.eval.runner import (
    DEFAULT_BACKOFF,
    LEAKAGE_RULE,
    ItemResult,
    eval_request,
    run_eval,
)
from parlance.eval.scorecard import glossary_sha256, run_glossary
from parlance.eval.significance import DEFAULT_SEED, SignificanceConfig
from parlance.eval.speed import machine_info, speed_report, write_speed
from parlance.eval.writeback import render_write_back_report, run_write_back_experiment
from parlance.models import GlossaryTerm
from parlance.pipeline.factory import build_glossary, memory_source
from parlance.pipeline.modes import (
    ABLATION_MODES,
    ModeFeatures,
    Variant,
    feature_variant,
    machines_for,
    mode_variant,
    parse_mode_variant,
    with_model,
    without_domain,
)
from parlance.pipeline.runner import TranslationPipeline
from parlance.profiles.translationese import packs_info
from parlance.prompt_template import PromptTemplateError
from parlance.translation_memory.repository import (
    EmptyTranslationMemoryRepository,
    InMemoryTranslationMemoryRepository,
    TranslationMemoryRepository,
)
from parlance.translation_metrics import CometUnavailableError, comet_scores
from parlance.translators.local import describe_local_model, model_endpoint


def _announce_run(variants: list[Variant], items: int, *, ablation: bool, concurrency: int) -> None:
    labels = ", ".join(v.label for v in variants)
    typer.echo(
        f"{'Ablation: ' if ablation else ''}{len(variants)} modes ({labels}) x {items} items "
        f"= about {len(variants) * items} model calls (one per item; retries not counted)"
        + (f", {concurrency} at a time" if concurrency > 1 else ""),
        err=True,
    )


def _parse_modes(value: str) -> list[Variant]:
    """Named modes, each optionally on a model: ``plain,full@ollama_chat/qwen3:8b``."""
    try:
        return [parse_mode_variant(m) for m in value.split(",") if m.strip()]
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--modes") from exc


def _variants(
    modes: str | None,
    feature_sets: list[str],
    ablation: bool,
    models: list[str] | None = None,
    no_domain: str | None = None,
) -> list[Variant]:
    """Named modes then custom sets, without duplicate labels; plain,glossary by default.

    ``no_domain`` names modes to run again with no domain (``full`` → ``full-no-domain``).
    With ``models``, every LLM variant on the default model also runs on each of
    those models (``full`` → ``full`` and ``full@<model>``), so the run compares them.
    """
    if ablation and modes is not None:
        raise typer.BadParameter("use either --modes or --ablation", param_hint="--ablation")
    if modes is None and not feature_sets and not ablation:
        modes = "plain,glossary"
    variants = [mode_variant(m) for m in ABLATION_MODES] if ablation else _parse_modes(modes or "")
    variants += [parse_feature_set(value) for value in feature_sets]
    if no_domain is not None:
        try:
            variants += [without_domain(v) for v in _parse_modes(no_domain)]
        except ValueError as exc:
            raise typer.BadParameter(str(exc), param_hint="--no-domain") from exc
    on_default = [v for v in variants if v.model is None and v.features.engine == "llm"]
    for model in models or []:
        try:
            variants += [with_model(v, model) for v in on_default]
        except ValueError as exc:
            raise typer.BadParameter(str(exc), param_hint="--models") from exc
    return list({v.label: v for v in variants}.values())


def _run_label(text: str, labels: set[str]) -> str | None:
    """The run's variant label ``text`` names: the label itself, a mode or a feature set."""
    text = text.strip()
    if text in labels:
        return text
    for parse in (parse_mode_variant, lambda t: feature_variant(t.split(","))):
        try:
            label = parse(text).label
        except ValueError:
            continue
        if label in labels:
            return label
    return None


# Features a variant is compared without by default (`_compare_pairs`), in table order.
COMPARED_WITHOUT = (
    "refine",
    "naturalize",
    "language_pack",
    "locale_formatting",
    "genre_conventions",
    "genre_rewrite",
)


def _compare_pairs(values: list[str], variants: list[Variant]) -> list[tuple[str, str]]:
    """``--compare A:B`` pairs, then the default pairs for passes added on top of a set.

    The default pairs compare a variant with the same features, model and domain minus
    one pass, when the run has that variant:

    - a refine variant against the same set without refine;
    - a naturalize variant against the same set without naturalize (PAR-221); a
      ``language_pack`` variant has none, because ``language_pack`` needs ``naturalize``;
    - a ``language_pack`` variant against the same set without the pack;
    - a ``locale_formatting`` variant against the same set without it (PAR-236);
    - a ``genre_conventions`` or ``genre_rewrite`` variant against the same set without that
      flag (PAR-235).

    Model names contain ``:``, so every split point is tried and the one where both sides
    name a variant of this run wins; none or more than one is an error.
    """
    labels = {v.label for v in variants}
    pairs: list[tuple[str, str]] = []
    for value in values:
        found = set()
        for at in (i for i, char in enumerate(value) if char == ":"):
            mode, base = _run_label(value[:at], labels), _run_label(value[at + 1 :], labels)
            if mode is not None and base is not None:
                found.add((mode, base))
        if len(found) != 1:
            problem = "is ambiguous" if found else "does not name two variants of this run"
            raise typer.BadParameter(
                f"{value!r} {problem}; the run's variants are: {', '.join(sorted(labels))}",
                param_hint="--compare",
            )
        [pair] = found
        if pair[0] == pair[1]:
            raise typer.BadParameter(
                f"{value!r} compares a variant with itself", param_hint="--compare"
            )
        pairs.append(pair)
    for v in variants:
        bases = [
            ModeFeatures(**{**asdict(v.features), name: False})
            for name in COMPARED_WITHOUT
            if getattr(v.features, name)
            # language_pack and genre_rewrite need naturalize, so no variant lacks only that
            and not (
                name == "naturalize" and (v.features.language_pack or v.features.genre_rewrite)
            )
        ]
        for without in bases:
            single = (without, v.model, v.no_domain)
            pairs.extend(
                (v.label, w.label) for w in variants if (w.features, w.model, w.no_domain) == single
            )
    return list(dict.fromkeys(pairs))


def _check_genre(genre: str | None, variants: list[Variant]) -> None:
    """Refuse a ``--genre`` no variant uses, and a feature that has none to follow."""
    needs = [
        name
        for name in ("locale_formatting", "genre_conventions", "genre_rewrite")
        if any(getattr(v.features, name) for v in variants)
    ]
    if genre is None and needs:  # a paid variant that differs in its label only
        raise typer.BadParameter(f"{needs[0]} needs --genre", param_hint="--features")
    if genre is not None and not needs and not any(v.features.language_pack for v in variants):
        raise typer.BadParameter(  # the manifest would name a genre no call used
            "needs a --features set with language_pack, genre_conventions, genre_rewrite or "
            "locale_formatting",
            param_hint="--genre",
        )


def _load_items(
    test_set: Path, limit: int | None, locale: list[str]
) -> tuple[list[EvalItem], dict[str, str]]:
    """The test set's first ``limit`` items with the `--target-locale` overrides, and those."""
    try:
        locales = parse_locales(locale)
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--target-locale") from exc
    try:
        return with_target_locales(load_dataset(test_set)[:limit], locales), locales
    except DatasetError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc


def _eval_glossary(items: list[EvalItem], glossary_csv: Path | None) -> list[GlossaryTerm]:
    """Every term an item's pair and domain can use; warns about bad expected_terms labels."""
    glossary = run_glossary(build_glossary(glossary_csv), items)
    for problem in label_problems(items, glossary):
        typer.secho(f"label warning: {problem}", fg=typer.colors.YELLOW, err=True)
    return glossary


def _document_variants(
    test_set: Path, items: list[EvalItem], variants: list[Variant]
) -> list[Variant]:
    """The variants that need per-document state; exits when `window` cannot run here."""
    document_variants = [v for v in variants if needs_documents(v)]
    if any(v.features.window for v in document_variants):
        try:
            check_window_allowed(test_set, items)
        except DocumentFeatureError as exc:
            typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
            raise typer.Exit(2) from exc
    return document_variants


def _shared_window_notes(variants: list[Variant]) -> list[str]:
    """Why `--share-answers` cannot give every `window` variant the same drafts, if so.

    A `window` prompt holds the variant's own earlier outputs, so once a pass after the
    draft changes one, the variant's later prompts are its own and nothing is shared.
    """
    own = [
        v.label
        for v in variants
        if v.features.window
        and (v.features.refine or v.features.naturalize or v.features.locale_formatting)
    ]
    if len(variants) < 2 or not own:
        return []
    return [
        f"--share-answers cannot give {', '.join(own)} the other variants' drafts throughout: "
        "with window, a prompt holds the variant's own earlier outputs, so after the first "
        "output its pass changes in a document, its drafts there are its own"
    ]


@dataclass(frozen=True)
class _PromptTemplates:
    """The prompt template ids a run's manifest names."""

    by_variant: dict[str, str]  # the LLM variants' translate prompts
    genre_rewrite: str | None  # None when no item's rewrite is shown a genre's conventions


def _prompt_templates_or_exit(
    pipeline: TranslationPipeline,
    items: list[EvalItem],
    variants: list[Variant],
    genre: str | None,
) -> _PromptTemplates:
    """The templates the run's requests will use, loaded before any call is paid for: a
    prompts folder that lacks one stops the run here, not after it."""
    requests = {
        v.label: [eval_request(i, v).model_copy(update={"genre": genre}) for i in items]
        for v in variants
        if v.features.engine == "llm"
    }
    try:
        return _PromptTemplates(
            by_variant={
                v.label: pipeline.prompt_template_id_for(v.features, requests[v.label])
                for v in variants
                if v.label in requests
            },
            genre_rewrite=pipeline.genre_rewrite_template_id_for(
                r for group in requests.values() for r in group
            ),
        )
    except PromptTemplateError as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc


def _document_manifest(
    pipeline: TranslationPipeline,
    variants: list[Variant],
    documents: EvalDocuments | None,
    window_size: int,
) -> dict[str, Any] | None:
    """translate.v2, the window size, how the context cost is charged, and each document's
    summary and defined terms per model; None when no variant used document context."""
    if not variants:
        return None
    return {
        "prompt_template": pipeline.prompt_template_id_for(variants[0].features),
        "variants": [v.label for v in variants],
        "window_size": window_size,
        "cost_charged_to": "the first item of each (variant, document, direction), at the "
        "price the call had when made; the run paid once per document and model",
        "documents": documents.records() if documents else [],
    }


def _consistency_manifest(
    results: list[ItemResult], glossary: list[GlossaryTerm], documents: EvalDocuments | None
) -> list[dict[str, Any]]:
    keys = {(r.doc_id, r.pair) for r in results}
    defined = {key: documents.defined_terms(key) for key in keys} if documents else {}
    return [
        {**row.model_dump(exclude={"terms_detail"}), "share": row.share}
        for row in consistency_rows(results, glossary, defined)
    ]


def _refine_manifest(settings: Settings, info: dict[str, str] | None) -> dict[str, Any] | None:
    if info is None:
        return None
    model = info["critic_model"]
    return {
        **info,
        "critic_endpoint": model_endpoint(model, settings.api_base_for(model)),
        "critic_completion_params": settings.completion_params_for(model),
    }


def _naturalize_manifest(
    info: dict[str, str] | None, variants: list[Variant], genre_template: str | None = None
) -> dict[str, Any] | None:
    if info is None or not any(v.features.naturalize for v in variants):
        return None
    manifest: dict[str, Any] = dict(info)
    if any(v.features.genre_rewrite for v in variants):
        manifest["genre_template"] = genre_template
    if any(v.features.language_pack or v.features.genre_rewrite for v in variants):
        manifest["packs"] = packs_info()
    return manifest


def _git_sha() -> str | None:
    try:
        sha = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607 - git from PATH
            capture_output=True,
            text=True,
            check=True,
            cwd=PROJECT_ROOT,
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],  # noqa: S607 - git from PATH
            capture_output=True,
            text=True,
            check=True,
            cwd=PROJECT_ROOT,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    return f"{sha}-dirty" if dirty else sha


def _dataset_version(test_set: Path) -> str | None:
    """``<dataset>@<version>`` from a manifest (sources.json) next to the test set, if any."""
    manifest_path = test_set.parent / "sources.json"
    if not manifest_path.exists():
        return None
    manifest = load_manifest(manifest_path)
    return f"{manifest.dataset}@{manifest.version}"


def evaluate(
    test_set: Annotated[
        Path, typer.Option("--set", exists=True, dir_okay=False, help="Test set JSONL.")
    ],
    modes: Annotated[
        str | None,
        typer.Option(help="Comma-separated modes (default plain,glossary unless --features)."),
    ] = None,
    feature_sets: Annotated[
        list[str] | None,
        typer.Option("--features", help=FeaturesHelp + " Repeat for several sets."),
    ] = None,
    ablation: Annotated[
        bool,
        typer.Option(
            help="Run glossary, full and every full-minus-<feature> mode; the summary then "
            "reports each feature's contribution. Replaces --modes."
        ),
    ] = False,
    models: Annotated[
        str | None,
        typer.Option(
            help="Comma-separated LiteLLM model strings to compare with PARLANCE_LLM_MODEL: "
            "every LLM mode also runs as <mode>@<model>. Or name one per mode in --modes, "
            "e.g. full,full@ollama_chat/qwen3:8b."
        ),
    ] = None,
    no_domain: Annotated[
        str | None,
        typer.Option(
            "--no-domain",
            help="Comma-separated modes to run again with no domain (no glossary or memory, "
            "neutral register), e.g. full → full-no-domain; the summary compares each with "
            "its mode. Term accuracy is still scored against the item's domain.",
        ),
    ] = None,
    compare: Annotated[
        list[str] | None,
        typer.Option(
            "--compare",
            help="A:B adds a Comparisons table: variant A minus variant B (chrF and term "
            "accuracy with paired significance, cost and latency per segment). A and B are "
            "labels of this run's variants, modes or feature sets, e.g. full@m:full. Repeat "
            "for several pairs. Each refine, naturalize, language_pack, genre_conventions, "
            "genre_rewrite or locale_formatting variant is compared with the same features "
            "without it anyway.",
        ),
    ] = None,
    glossary_csv: GlossaryCsvOption = None,
    memory_file: MemoryFileOption = None,
    out_dir: Annotated[Path | None, typer.Option("--out", help="Runs directory.")] = None,
    limit: Annotated[int | None, typer.Option(help="Only the first N items.")] = None,
    comet: Annotated[bool, typer.Option(help="Also score COMET (needs --extra comet).")] = False,
    bootstrap_resamples: Annotated[
        int, typer.Option(help="Paired bootstrap resamples for confidence intervals.")
    ] = 1000,
    permutation_trials: Annotated[
        int, typer.Option(help="Approximate randomization trials for p-values.")
    ] = 10000,
    seed: Annotated[
        int, typer.Option(help="Seed for resampling; recorded in the manifest.")
    ] = DEFAULT_SEED,
    quiet: Annotated[
        bool,
        typer.Option(help="No per-item progress lines (warnings and errors still print)."),
    ] = False,
    concurrency: Annotated[
        int,
        typer.Option(
            min=1,
            help="Model calls in flight at once. Results are written in item order and are "
            "the same as with 1 (the default); only the order of progress lines changes.",
        ),
    ] = 1,
    quality_estimate: QualityEstimateOption = None,
    target_locale: Annotated[
        list[str] | None,
        typer.Option(
            "--target-locale",
            help="A locale for every item whose target is in its language and sets none, "
            "e.g. en-US (the default is the language's own, en-GB for English). The "
            "translator, the gates and eval-score's critic all use it; it is recorded in the "
            "manifest. Repeat for several languages.",
        ),
    ] = None,
    genre: GenreOption = None,
    share_answers: Annotated[
        bool,
        typer.Option(
            "--share-answers",
            help="Send each distinct prompt once and give every variant that answer, so "
            "variants that differ only after the draft start from the same draft (drafts "
            "differ from call to call even at temperature 0; not with window, whose prompts "
            "hold the variant's own outputs). Costs are still counted per variant; times are "
            "left out, since a shared answer takes none.",
        ),
    ] = False,
) -> None:
    """Translate a test set in each mode; write results, summary table and manifest."""
    model_list = [m.strip() for m in models.split(",") if m.strip()] if models else None
    variants = _variants(modes, feature_sets or [], ablation, model_list, no_domain)
    compare_pairs = _compare_pairs(compare or [], variants)
    try:
        significance = SignificanceConfig(
            bootstrap_resamples=bootstrap_resamples,
            permutation_trials=permutation_trials,
            seed=seed,
        )
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    items, locales = _load_items(test_set, limit, target_locale or [])
    _check_genre(genre, variants)
    notes = genre_notes(genre, variants, {i.target_lang for i in items})
    for note in notes + (_shared_window_notes(variants) if share_answers else []):
        typer.secho(f"warning: {note}", fg=typer.colors.YELLOW, err=True)

    settings = get_settings()
    glossary = _eval_glossary(items, glossary_csv)
    document_variants = _document_variants(test_set, items, variants)

    uses_memory = any(v.features.memory for v in variants) and settings.memory_limit > 0
    # Modes without the memory feature never touch Postgres or load an embedder.
    memory: TranslationMemoryRepository = (
        build_memory_or_exit(settings, memory_file, glossary_csv)
        if uses_memory
        else EmptyTranslationMemoryRepository()
    )
    pipeline = build_or_exit(
        settings,
        glossary_csv,
        machines=machines_for(variants),
        memory=memory,
        models=[v.model for v in variants if v.model],
        quality_estimate=quality_estimate,
        # The eval retries a rate-limited item; a silently kept draft would bias the
        # naturalize measure.
        naturalize_raises_rate_limits=True,
        share_answers=share_answers,
    )
    prompt_templates = _prompt_templates_or_exit(pipeline, items, variants, genre)
    memory_snapshot = memory.snapshot()
    uses_llm = any(v.features.engine == "llm" for v in variants)
    documents = (
        EvalDocuments.from_test_set(
            test_set, pipeline.document_context, window_size=settings.window_size
        )
        if document_variants
        else None
    )
    variant_models = {
        v.label: v.model or settings.llm_model for v in variants if v.features.engine == "llm"
    }

    reporter = ProgressReporter(total=len(variants) * len(items))

    def progress(r: ItemResult) -> None:
        line = reporter.line(r)  # always counted, so --quiet changes nothing but output
        if not quiet:
            typer.echo(line, err=True)

    _announce_run(variants, len(items), ablation=ablation, concurrency=concurrency)
    started = datetime.now(UTC)
    with flushing_traces(pipeline):
        results = run_eval(
            items,
            variants,
            pipeline.translate,
            glossary,
            progress,
            concurrency=concurrency,
            tracer=pipeline.tracer,
            run_id=run_id(started),
            documents=documents,
            genre=genre,
        )

    if comet:
        ok = [r for r in results if r.hypothesis is not None]
        try:
            scores = comet_scores(
                [r.source for r in ok], [r.hypothesis or "" for r in ok], [r.reference for r in ok]
            )
        except CometUnavailableError as exc:
            typer.secho(f"COMET skipped: {exc}", fg=typer.colors.YELLOW, err=True)
        else:
            for r, score in zip(ok, scores, strict=True):
                r.comet = score

    run_dir = new_run_dir(out_dir or settings.runs_dir, run_id(started))
    manifest = {
        # The folder name eval gave the run: its stable id, whatever the folder is renamed to
        # (experiments record, PAR-201).
        "run_id": run_dir.name,
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "dataset": test_set.as_posix(),
        "dataset_sha256": dataset_sha256(test_set),
        "dataset_version": _dataset_version(test_set),
        # A smaller fixed test set (`dataset subset`): name, size, source, seed; else None.
        "subset": subset_info(test_set),
        "items": len(items),
        # `--target-locale` (PAR-208): {language: locale} for item targets that set none;
        # eval-score applies the same, so its critic and gates see what the translator saw.
        "target_locale_overrides": locales,
        # `--genre` (PAR-234): the genre every request named; None = not said.
        "genre": genre,
        "review_status": dict(Counter(i.review_status or "none" for i in items)),
        "origins": sorted({i.origin for i in items}),
        "modes": [v.label for v in variants],
        # Model calls in flight at once (--concurrency); results are in item order either way.
        "concurrency": concurrency,
        # Where the run's client ran (PAR-229): speed numbers compare only on the same one.
        "machine": machine_info(),
        # System messages marked as prompt-cache breakpoints (PAR-175; Anthropic models only).
        "prompt_cache": settings.prompt_cache,
        # Identical prompts answered once (`--share-answers`, PAR-239): the summary and
        # speed.json then have no times, and the run cost less than its variants' sum.
        "share_answers": share_answers,
        # Calls retried after a rate limit (HTTP 429), and the backoff used (PAR-54).
        "rate_limit_retries": sum(r.rate_limit_retries for r in results),
        "rate_limit_backoff": asdict(DEFAULT_BACKOFF),
        # Exact flags per mode / feature set, so the run can be reproduced.
        "feature_sets": {v.label: asdict(v.features) for v in variants},
        # Variants whose requests had no domain (`--no-domain`); scored on the item's domain.
        "no_domain_variants": [v.label for v in variants if v.no_domain],
        # (variant, baseline) pairs of the Comparisons table: --compare, then refine defaults.
        "compare": [list(pair) for pair in compare_pairs],
        "llm_model": settings.llm_model,
        "llm_temperature": settings.llm_temperature,
        # Scheme, host and port only (no credentials or path); None = a cloud provider's
        # default endpoint. An Ollama model without one records Ollama's default.
        "llm_endpoint": model_endpoint(settings.llm_model, settings.llm_api_base),
        # Digest and quantization when a local server reports them (Ollama), else None.
        "llm_model_details": describe_local_model(settings.llm_model, settings.llm_api_base)
        if uses_llm
        else None,
        # The model each LLM variant ran on; a `<mode>@<model>` label names a non-default one.
        "variant_models": variant_models,
        # Every model the run used, with its endpoint and (Ollama) weights.
        "llm_models": {
            model: {
                "endpoint": model_endpoint(model, settings.api_base_for(model)),
                "details": describe_local_model(model, settings.api_base_for(model)),
                # Extra litellm.completion arguments (PARLANCE_LLM_COMPLETION_PARAMS).
                "completion_params": settings.completion_params_for(model),
            }
            for model in dict.fromkeys(variant_models.values())
        },
        # Rates for models LiteLLM has no price for; each summary row's `pricing`
        # says which source its costs came from (provider, configured, not priced).
        "pricing": {
            "usd_per_1k_input_tokens": settings.llm_usd_per_1k_input_tokens,
            "usd_per_1k_output_tokens": settings.llm_usd_per_1k_output_tokens,
            "applies_to": "models without a LiteLLM price (a 0.0 price for a local model "
            "counts as none)",
        },
        "prompt_template": pipeline.prompt_template_id if uses_llm else None,
        # The template each LLM variant ran on: any document feature, `stable_prefix`
        # included, uses the document template (PARLANCE_DOCUMENT_TEMPLATE_VERSION). The genre
        # section is named when at least one item was shown it; results.jsonl has each item's.
        "variant_prompt_templates": prompt_templates.by_variant,
        "document_template_version": settings.document_template_version,
        # Document context (PAR-176): translate.v2, the window size, how its cost is
        # charged, and each document's summary and defined terms per model.
        "document_context": _document_manifest(
            pipeline, document_variants, documents, settings.window_size
        ),
        # Same term, same rendering across the document, per variant (PAR-176).
        "consistency": _consistency_manifest(results, glossary, documents),
        # Reference-free quality estimate per segment (PAR-65); None when it was off.
        "quality_estimate": pipeline.quality_estimator_info,
        # Refine pass (PAR-166): critic, both templates, scope and severity floor, with the
        # critic's endpoint and completion params; None when no variant used `refine`.
        "refine": _refine_manifest(settings, pipeline.refine_info)
        if any(v.features.refine for v in variants)
        else None,
        # Naturalize pass (PAR-220): the rewriter's template id; None when no variant
        # used `naturalize`. What it did per variant is in `naturalize_counts`. With a
        # `language_pack` variant, every shipped translationese pack's id and review
        # status by language (PAR-219), so a result can say its pack was unreviewed.
        "naturalize": _naturalize_manifest(
            pipeline.naturalize_info,
            variants,
            prompt_templates.genre_rewrite,
        ),
        # Genre conventions in a prompt (PAR-235): the packs they came from, by language;
        # None when no variant used `genre_conventions` or `genre_rewrite`.
        "genre_conventions": {"packs": packs_info()}
        if any(v.features.genre_conventions or v.features.genre_rewrite for v in variants)
        else None,
        # Locale formatting (PAR-236): the packs whose genre entry the rule followed, by
        # language; None when no variant used `locale_formatting`.
        "locale_formatting": {"packs": packs_info()}
        if any(v.features.locale_formatting for v in variants)
        else None,
        # Google / DeepL baselines (PAR-203): model and endpoint host only.
        "machine_translators": pipeline.machine_translators_info,
        "glossary_source": glossary_csv.as_posix() if glossary_csv else "postgres",
        # A content hash of the terms the run loaded (PAR-201), whatever their source.
        "glossary_sha256": glossary_sha256(glossary),
        "glossary_terms": len(glossary),
        "translation_memory": {
            "source": memory_source(memory_file, glossary_csv) if uses_memory else "none",
            "limit": settings.memory_limit,
            "min_score": settings.memory_min_score,
            "snapshot": memory_snapshot,
            "leakage_rule": LEAKAGE_RULE,
        },
        "git_sha": _git_sha(),
        "versions": {
            "parlance": __version__,
            "python": platform.python_version(),
            "litellm": package_version("litellm"),
            "sacrebleu": package_version("sacrebleu"),
            "numpy": package_version("numpy"),
            "pythainlp": package_version("pythainlp"),
        },
    }
    write_run(run_dir, results, manifest, significance)
    typer.echo((run_dir / "summary.md").read_text(encoding="utf-8"))
    typer.echo(f"Wrote {run_dir}")
    failed = [r for r in results if r.error and not r.unsupported]
    if failed and len(failed) == len([r for r in results if not r.unsupported]):
        typer.secho("Every item failed; see results.jsonl", fg=typer.colors.RED, err=True)
        raise typer.Exit(1)


def evaluate_write_back(
    test_set: Annotated[
        Path, typer.Option("--set", exists=True, dir_okay=False, help="Test set JSONL.")
    ],
    memory_file: Annotated[
        Path,
        typer.Option(
            "--memory-file",
            exists=True,
            dir_okay=False,
            help="Translation memory (.csv/.jsonl) both conditions start from.",
        ),
    ],
    glossary_csv: GlossaryCsvOption = None,
    review_fraction: Annotated[
        float, typer.Option(help="Share of each document's units written back as reviewed.")
    ] = 0.5,
    concurrency: Annotated[int, typer.Option(min=1, help="Model calls in flight at once.")] = 1,
    out_dir: Annotated[Path | None, typer.Option("--out", help="Runs directory.")] = None,
    seed: Annotated[int, typer.Option(help="Seed for resampling.")] = DEFAULT_SEED,
) -> None:
    """Measure review write-back: does memory with reviewed earlier units help later ones?

    Splits the test set by unit (both directions of a clause together), writes the
    first part's references back as reviewed translations, then translates the rest
    in full mode with and without them and compares item by item. Memory is held in
    memory (from --memory-file); nothing is written to Postgres.
    """
    try:
        items = load_dataset(test_set)
    except DatasetError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc
    settings = get_settings()
    glossary = _eval_glossary(items, glossary_csv)
    memories = [build_memory_or_exit(settings, memory_file, glossary_csv) for _ in range(2)]
    baseline_memory, write_back_memory = memories
    if not isinstance(write_back_memory, InMemoryTranslationMemoryRepository):
        raise typer.BadParameter("needs a memory file", param_hint="--memory-file")
    pipelines = [build_or_exit(settings, glossary_csv, memory=memory) for memory in memories]
    snapshot_before = write_back_memory.snapshot()
    significance = SignificanceConfig(seed=seed)
    reporter = ProgressReporter(total=2 * len(items))  # an upper bound: one part is translated

    started = datetime.now(UTC)
    with flushing_traces(pipelines[0]), flushing_traces(pipelines[1]):
        run = run_write_back_experiment(
            items,
            baseline_translate=pipelines[0].translate,
            write_back_translate=pipelines[1].translate,
            write_back_memory=write_back_memory,
            glossary=glossary,
            review_fraction=review_fraction,
            concurrency=concurrency,
            significance=significance,
            request_id=run_id(started),
            on_progress=lambda r: typer.echo(reporter.line(r), err=True),
        )
    manifest = {
        "experiment": "write-back (PAR-63)",
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "dataset": test_set.as_posix(),
        "dataset_sha256": dataset_sha256(test_set),
        "dataset_version": _dataset_version(test_set),
        "review_status": dict(Counter(i.review_status or "none" for i in items)),
        "split": {
            "rule": "units (item id without direction) in test set order; the first "
            "review_fraction of each document's units is written back",
            "review_fraction": review_fraction,
            "reviewed_items": len(run.split.reviewed),
            "evaluated_items": len(run.split.evaluated),
            "reviewed_item_ids": [i.id for i in run.split.reviewed],
        },
        "write_back": dict(Counter(o.status for o in run.review_outcomes)),
        "llm_model": settings.llm_model,
        "llm_temperature": settings.llm_temperature,
        "prompt_template": pipelines[0].prompt_template_id,
        "glossary_source": glossary_csv.as_posix() if glossary_csv else "postgres",
        "translation_memory": {
            "source": memory_file.as_posix(),
            "limit": settings.memory_limit,
            "min_score": settings.memory_min_score,
            "snapshot_without": baseline_memory.snapshot(),
            "snapshot_before_write_back": snapshot_before,
            "snapshot_with": write_back_memory.snapshot(),
            "leakage_rule": LEAKAGE_RULE,
        },
        "concurrency": concurrency,
        "significance": significance.to_manifest(),
        "git_sha": _git_sha(),
        "versions": {"parlance": __version__, "python": platform.python_version()},
        "summary": [row.model_dump() for row in run.rows],
    }
    header = [
        f"# Review write-back experiment — {manifest['started_at']}",
        "",
        f"- Dataset: `{test_set.as_posix()}` (version `{manifest['dataset_version']}`, "
        f"sha256 `{str(manifest['dataset_sha256'])[:12]}`)",
        f"- LLM: `{settings.llm_model}`; mode `full`; prompt `{manifest['prompt_template']}`",
        f"- Memory: `{memory_file.as_posix()}` + {len(run.split.reviewed)} reviewed entries "
        f"(write-back condition only); limit {settings.memory_limit}, "
        f"min score {settings.memory_min_score}; leakage guard on",
        f"- Git: `{manifest['git_sha']}`",
    ]
    run_dir = new_run_dir(out_dir or settings.runs_dir, f"{run_id(started)}-write-back")
    run_dir.mkdir(parents=True, exist_ok=True)
    with (run_dir / "results.jsonl").open("w", encoding="utf-8") as handle:
        for r in run.results:
            handle.write(r.model_dump_json() + "\n")
    (run_dir / "comparisons.json").write_text(
        json.dumps([c.model_dump() for c in run.comparisons], indent=2), encoding="utf-8"
    )
    (run_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    summary = render_write_back_report(run, header)
    (run_dir / "summary.md").write_text(summary, encoding="utf-8")
    typer.echo(summary)
    typer.echo(f"Wrote {run_dir}")


def evaluate_speed(
    run_dir: Annotated[
        Path,
        typer.Argument(exists=True, file_okay=False, help="An eval run directory (results.jsonl)."),
    ],
) -> None:
    """Write the run's speed.json from results.jsonl: latency, calls and cost (PAR-229).

    Eval writes speed.json itself; this rebuilds it, e.g. for a run made before PAR-229,
    whose item times, stage times and model calls show as "–" (it has model time, tokens
    and cost). No model call.
    """
    results_file, manifest_file = run_dir / "results.jsonl", run_dir / "manifest.json"
    if not results_file.is_file():
        typer.secho(f"error: no results.jsonl in {run_dir}", fg=typer.colors.RED, err=True)
        raise typer.Exit(1)
    with results_file.open(encoding="utf-8") as handle:
        results = [ItemResult.model_validate_json(line) for line in handle if line.strip()]
    manifest = (
        json.loads(manifest_file.read_text(encoding="utf-8")) if manifest_file.is_file() else {}
    )
    path = write_speed(run_dir, speed_report(results, manifest))
    typer.echo(f"Wrote {path}")


DEFAULT_THRESHOLDS_OPTION = ",".join(f"{t:g}" for t in DEFAULT_THRESHOLDS)


def evaluate_flagging(
    run_dir: Annotated[
        Path,
        typer.Argument(exists=True, file_okay=False, help="An eval run directory (results.jsonl)."),
    ],
    thresholds: Annotated[
        str, typer.Option(help="Comma-separated confidence thresholds to evaluate.")
    ] = DEFAULT_THRESHOLDS_OPTION,
    bad_chrf: Annotated[
        float, typer.Option(help="An item whose sentence chrF is below this is bad.")
    ] = BAD_CHRF_BELOW,
    tune_set: Annotated[
        Path | None,
        typer.Option(
            exists=True,
            dir_okay=False,
            help="Choose the threshold on these items (a test set JSONL, e.g. the S subset) "
            "and report it on the other items.",
        ),
    ] = None,
    target_recall: Annotated[
        float,
        typer.Option(min=0.0, max=1.0, help="Share of bad items the chosen threshold must catch."),
    ] = DEFAULT_TARGET_RECALL,
) -> None:
    """Flag rate vs bad items caught per threshold, from a run's stored segment signals.

    No model call: decisions are re-made from results.jsonl. Writes flagging.md and
    flagging.json into the run directory.
    """
    try:
        levels = [float(t) for t in thresholds.split(",") if t.strip()]
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--thresholds") from exc
    results_file = run_dir / "results.jsonl"
    if not results_file.is_file():
        typer.secho(f"error: no results.jsonl in {run_dir}", fg=typer.colors.RED, err=True)
        raise typer.Exit(1)
    with results_file.open(encoding="utf-8") as handle:
        results = [ItemResult.model_validate_json(line) for line in handle if line.strip()]
    rows = flagging_rows(results, levels, bad_chrf)
    if not rows:
        typer.secho(
            "error: no item has segment signals (a run written before PAR-64?)",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(1)
    held_out = (
        held_out_rows(
            results,
            {item.id for item in load_dataset(tune_set)},
            levels,
            bad_chrf,
            target_recall,
        )
        if tune_set is not None
        else []
    )
    coverage = quality_coverage(results, bad_chrf)
    text = "\n".join(render_flagging(rows, bad_chrf, held_out, coverage)).strip() + "\n"
    (run_dir / "flagging.md").write_text(text, encoding="utf-8")
    (run_dir / "flagging.json").write_text(
        json.dumps(
            {
                "bad_chrf_below": bad_chrf,
                "thresholds": levels,
                "tune_set": tune_set.as_posix() if tune_set else None,
                "target_recall": target_recall if tune_set else None,
                "rows": [row.model_dump() for row in rows],
                "held_out": [row.model_dump() for row in held_out],
                "quality_coverage": [c.model_dump() for c in coverage],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    typer.echo(text)
    typer.echo(f"Wrote {run_dir / 'flagging.md'} and flagging.json")
