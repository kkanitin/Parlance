import os
from pathlib import Path

import pytest

from parlance.glossary.importer import read_glossary_csv
from parlance.models import GlossaryTerm, LangPair

ROOT = Path(__file__).resolve().parents[1]

# Before any test module imports the API, which instruments itself for OpenTelemetry when
# an OTLP endpoint is set (PAR-216): a developer's `.env` must not send test spans anywhere.
# Blank values win over `.env` and count as unset.
for _name in ("OTEL_EXPORTER_OTLP_ENDPOINT", "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"):
    os.environ[_name] = ""
GLOSSARY_CSV = ROOT / "data" / "glossary.csv"


@pytest.fixture
def en_th() -> LangPair:
    return LangPair(
        source_lang="en", target_lang="th", source_locale="en-GB", target_locale="th-TH"
    )


@pytest.fixture
def th_en() -> LangPair:
    return LangPair(
        source_lang="th", target_lang="en", source_locale="th-TH", target_locale="en-GB"
    )


@pytest.fixture
def glossary_terms() -> list[GlossaryTerm]:
    return read_glossary_csv(GLOSSARY_CSV)
