from pathlib import Path

import pytest

from parlance.glossary.importer import read_glossary_csv
from parlance.models import GlossaryTerm, LangPair

ROOT = Path(__file__).resolve().parents[1]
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
