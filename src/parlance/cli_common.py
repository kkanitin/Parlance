"""Options and helpers shared by the ``parlance`` command modules.

It imports no command module, so every one of them can import it.
"""

from collections.abc import Collection, Iterable, Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated

import typer

from parlance.config import Settings
from parlance.pipeline.factory import build_memory, build_pipeline
from parlance.pipeline.modes import FEATURE_NAMES, Variant, feature_variant
from parlance.pipeline.runner import TranslationPipeline, genre_warning
from parlance.profiles import get_profile
from parlance.profiles.translationese import GENRE_KEY
from parlance.tracing import Tracer, TracingConfigError
from parlance.translation_memory.embedder import EmbedderUnavailableError
from parlance.translation_memory.importer import TranslationMemoryImportError
from parlance.translation_memory.repository import TranslationMemoryRepository
from parlance.translators.deepl import DeepLError
from parlance.translators.google_translate import GoogleTranslateError

GlossaryCsvOption = Annotated[
    Path | None,
    typer.Option(
        "--glossary-csv",
        exists=True,
        dir_okay=False,
        help="Read the glossary from this CSV (both directions) instead of Postgres.",
    ),
]
FeaturesHelp = (
    "Custom LLM feature set instead of a named mode, e.g. glossary,memory "
    f"({', '.join(FEATURE_NAMES)})."
)

MemoryFileOption = Annotated[
    Path | None,
    typer.Option(
        "--memory-file",
        exists=True,
        dir_okay=False,
        help="Read the translation memory from this .csv/.jsonl (both directions) "
        "instead of Postgres. With --glossary-csv and no --memory-file, full mode has no memory.",
    ),
]


def _genre_key(value: str | None) -> str | None:
    """``--genre`` as a key; blank = not said. Refused when it cannot be one ("Statute law")."""
    genre = (value or "").strip()
    if genre and not GENRE_KEY.fullmatch(genre):
        raise typer.BadParameter(f"{genre!r} is not a genre key: use lowercase [a-z0-9_]")
    return genre or None


GenreOption = Annotated[
    str | None,
    typer.Option(
        "--genre",
        callback=_genre_key,
        help="The text's genre, e.g. legislation or general_prose. With the language_pack "
        "feature it chooses the native excerpt and names the genre in the naturalize "
        "prompts; with genre_conventions or genre_rewrite it chooses the set phrases and "
        "excerpts in the translate or naturalize prompt; with locale_formatting, the digits "
        "and list punctuation. In translate, a named LLM mode turns locale_formatting on when "
        "a genre is given; an explicit --features set is used exactly.",
    ),
]


def genre_notes(
    genre: str | None, variants: Sequence[Variant], targets: Iterable[str]
) -> list[str]:
    """`genre_warning` for each target, before any call; one line per reason."""
    packed = any(v.features.language_pack for v in variants)
    formatted = any(v.features.locale_formatting for v in variants)
    conventions = any(v.features.genre_conventions or v.features.genre_rewrite for v in variants)
    notes = {
        genre_warning(
            genre,
            get_profile(t),
            language_pack=packed,
            locale_formatting=formatted,
            conventions=conventions,
        )
        for t in targets
    }
    return sorted(note for note in notes if note is not None)


DomainOption = Annotated[
    str,
    typer.Option(help='Glossary/TM domain; "" = no domain (no glossary or memory).'),
]


QualityEstimateOption = Annotated[
    bool | None,
    typer.Option(
        "--quality-estimate/--no-quality-estimate",
        help="Rate each segment with the LLM judge (one extra call; PARLANCE_JUDGE_MODEL). "
        "Default: PARLANCE_QUALITY_ESTIMATE (off).",
    ),
]


def exit_if_off(enabled: bool, method: str, setting: str) -> None:
    """Stop a command whose translation method is turned off (PAR-246), naming its setting."""
    if enabled:
        return
    typer.secho(
        f"error: {method} is turned off; set {setting}=true to turn it on",
        fg=typer.colors.RED,
        err=True,
    )
    raise typer.Exit(2)


def build_or_exit(
    settings: Settings,
    glossary_csv: Path | None,
    *,
    machines: Collection[str] = (),
    memory_file: Path | None = None,
    memory: TranslationMemoryRepository | None = None,
    models: list[str] | None = None,
    tracer: Tracer | None = None,
    quality_estimate: bool | None = None,
    naturalize_raises_rate_limits: bool = False,
    share_answers: bool = False,
) -> TranslationPipeline:
    try:
        return build_pipeline(
            settings,
            glossary_csv=glossary_csv,
            machines=machines,
            memory_file=memory_file,
            memory=memory,
            models=models or [],
            tracer=tracer,
            quality_estimate=quality_estimate,
            naturalize_raises_rate_limits=naturalize_raises_rate_limits,
            share_answers=share_answers,
        )
    except (
        GoogleTranslateError,
        DeepLError,
        EmbedderUnavailableError,
        TracingConfigError,
    ) as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc
    except TranslationMemoryImportError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc


def run_id(started: datetime) -> str:
    """Names the run directory and, when tracing, the run's trace session."""
    return started.strftime("%Y%m%dT%H%M%SZ")


def new_run_dir(parent: Path, name: str) -> Path:
    """Create and return ``parent/name``, or ``name-2``, ``name-3``... if it exists.

    Two runs started in the same second (e.g. one per test set, side by side) would
    otherwise share a directory, and the last to finish would overwrite the other.
    """
    parent.mkdir(parents=True, exist_ok=True)
    suffix = 1
    while True:
        candidate = parent / (name if suffix == 1 else f"{name}-{suffix}")
        try:
            candidate.mkdir()
        except FileExistsError:
            suffix += 1
            continue
        return candidate


@contextmanager
def flushing_traces(pipeline: TranslationPipeline) -> Iterator[None]:
    """Send the run's trace spans at the end, even when it fails (those matter most)."""
    try:
        yield
    finally:
        pipeline.flush_traces()


def build_memory_or_exit(
    settings: Settings, memory_file: Path | None, glossary_csv: Path | None
) -> TranslationMemoryRepository:
    try:
        return build_memory(settings, memory_file, glossary_csv)
    except EmbedderUnavailableError as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc
    except TranslationMemoryImportError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc


def parse_feature_set(value: str) -> Variant:
    try:
        return feature_variant(value.split(","))
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--features") from exc
