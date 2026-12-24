from pathlib import Path

import pytest
from typer.testing import CliRunner

from parlance.cli import app
from parlance.config import Settings
from parlance.models import LangPair
from parlance.pipeline.factory import build_memory, build_pipeline, memory_source
from parlance.translation_memory.embedder import EmbedderUnavailableError
from parlance.translation_memory.repository import (
    EmptyTranslationMemoryRepository,
    InMemoryTranslationMemoryRepository,
    PostgresTranslationMemoryRepository,
)

ROOT = Path(__file__).resolve().parents[2]
GLOSSARY_CSV = ROOT / "data" / "glossary.csv"
MEMORY_CSV = ROOT / "data" / "translation_memory.csv"
FIRE = "The insurer shall indemnify the insured for loss caused by fire."


def _settings(**kwargs: object) -> Settings:
    return Settings.model_validate({"embedder": "hashing"} | kwargs)


def test_memory_file_builds_bidirectional_in_memory_repository(
    en_th: LangPair, th_en: LangPair
) -> None:
    memory = build_memory(_settings(), MEMORY_CSV, GLOSSARY_CSV)
    assert isinstance(memory, InMemoryTranslationMemoryRepository)
    assert len(memory) == 24
    [match] = memory.search(en_th, "insurance", FIRE, 3)
    assert match.target_text.endswith("อุทกภัย")
    assert memory.search(th_en, "insurance", match.target_text, 1)[0].score == 1.0


def test_db_less_run_without_memory_file_has_no_memory() -> None:
    assert memory_source(None, GLOSSARY_CSV) == "none"
    assert isinstance(
        build_memory(_settings(), None, GLOSSARY_CSV), EmptyTranslationMemoryRepository
    )


def test_postgres_is_the_default() -> None:
    assert memory_source(None, None) == "postgres"
    assert isinstance(build_memory(_settings()), PostgresTranslationMemoryRepository)


def test_min_score_setting_is_applied(en_th: LangPair) -> None:
    memory = build_memory(_settings(memory_min_score=0.99), MEMORY_CSV, GLOSSARY_CSV)
    assert memory.search(en_th, "insurance", FIRE, 3) == []


def test_missing_embed_extra_fails_clearly() -> None:
    with pytest.raises(EmbedderUnavailableError, match="uv sync --extra embed"):
        build_memory(_settings(embedder="bge-m3"), MEMORY_CSV)


def test_pipeline_uses_memory_limit_setting() -> None:
    pipeline = build_pipeline(
        _settings(memory_limit=1), glossary_csv=GLOSSARY_CSV, memory_file=MEMORY_CSV
    )
    assert pipeline._memory_limit == 1


def test_dry_run_shows_memory_examples_in_full_mode() -> None:
    args = ["translate", "--mode", "full", "--dry-run", "--glossary-csv", str(GLOSSARY_CSV)]
    result = CliRunner().invoke(app, [*args, "--memory-file", str(MEMORY_CSV), FIRE])
    assert result.exit_code == 0, result.output
    assert "# memory: 1 examples" in result.output
    assert "Approved translations of similar segments" in result.output
    assert "ความเสียหายที่เกิดจากอุทกภัย" in result.output


def test_dry_run_glossary_mode_has_no_memory_section() -> None:
    args = ["translate", "--mode", "glossary", "--dry-run", "--glossary-csv", str(GLOSSARY_CSV)]
    result = CliRunner().invoke(app, [*args, "--memory-file", str(MEMORY_CSV), FIRE])
    assert result.exit_code == 0, result.output
    assert "# memory: 0 examples" in result.output
    assert "Approved translations" not in result.output


def test_a_prompts_folder_without_the_naturalize_template_still_builds(tmp_path: Path) -> None:
    for template in (ROOT / "src" / "parlance" / "prompts").glob("*.md"):
        if not template.name.startswith("naturalize."):
            (tmp_path / template.name).write_bytes(template.read_bytes())
    pipeline = build_pipeline(_settings(prompts_dir=tmp_path), glossary_csv=GLOSSARY_CSV)
    assert pipeline.naturalize_info is None  # only a naturalize request is refused
    assert build_pipeline(_settings(), glossary_csv=GLOSSARY_CSV).naturalize_info is not None


def test_a_prompts_folder_without_the_meaning_check_template_refuses_naturalize(
    tmp_path: Path,
) -> None:
    # A folder copied before PAR-237: naturalize would otherwise keep rewrites unchecked.
    for template in (ROOT / "src" / "parlance" / "prompts").glob("*.md"):
        if not template.name.startswith("meaning_check."):
            (tmp_path / template.name).write_bytes(template.read_bytes())
    pipeline = build_pipeline(_settings(prompts_dir=tmp_path), glossary_csv=GLOSSARY_CSV)
    assert pipeline.naturalize_info is None  # so a naturalize request is refused


def test_a_blank_meaning_model_uses_the_translator() -> None:
    # The local-model override blanks it so no rewrite is sent to a cloud model.
    settings = _settings(naturalize_meaning_model="")
    assert settings.naturalize_meaning_model is None
    info = build_pipeline(settings, glossary_csv=GLOSSARY_CSV).naturalize_info
    assert info is not None
    assert info["meaning_check_model"] == "translator"
