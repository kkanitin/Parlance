"""Real OCR (RapidOCR) on the fixture scans and images.

Needs the ``ocr`` extra and RapidOCR's models, so it is not run by default or in CI:

    uv sync --extra ocr
    uv run pytest -m ocr                    # RapidOCR downloads its models on first use
    PARLANCE_OCR_MODELS_DIR=<dir> uv run pytest -m ocr   # or use downloaded model files

Thai words must come out whole: a space OCR inserts between two Thai letters breaks
glossary matching (Thai terms match as substrings) and sentence splitting, so the
spaces of every recognised block must equal the source's. Character errors are only
bounded (the fixtures' Thai is clean print; a real scan does worse).
"""

import os
import sys
from pathlib import Path

import pytest
from rapidfuzz.distance import Levenshtein

from parlance.profiles import get_profile
from parlance.sources.document import DocumentSource
from parlance.sources.ocr import RapidOcrEngine, read_image

pytest.importorskip("rapidocr", reason="needs the ocr extra: uv sync --extra ocr")

pytestmark = pytest.mark.ocr

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "documents"
sys.path.insert(0, str(FIXTURES))
import build_fixtures  # type: ignore[import-not-found]  # noqa: E402

MAX_THAI_CER = 0.06  # measured about 2% on these fixtures (a dropped tone mark or two)


def _engine() -> RapidOcrEngine:
    models = os.environ.get("PARLANCE_OCR_MODELS_DIR")
    return RapidOcrEngine(Path(models) if models else None)


def _reference(policy: list[tuple[str, object]]) -> list[str]:
    texts: list[str] = []
    for kind, value in policy:
        if kind == "table":
            assert isinstance(value, list)
            texts += [cell for row in value for cell in row]
        else:
            texts.append(str(value))
    return texts


def _check(texts: list[str], reference: list[str], max_cer: float) -> None:
    assert len(texts) == len(reference)
    errors = sum(
        Levenshtein.distance(got, want) for got, want in zip(texts, reference, strict=True)
    )
    assert errors / sum(map(len, reference)) <= max_cer
    for got, want in zip(texts, reference, strict=True):
        assert got.count(" ") == want.count(" "), (got, want)


def test_thai_image_keeps_words_whole_and_its_table() -> None:
    data = (FIXTURES / "ocr_th.png").read_bytes()

    document = read_image(data, _engine(), get_profile("th"), max_pixels=10**8)

    texts = [b.text for b in document.blocks]
    _check(texts, _reference(build_fixtures.TH_POLICY), MAX_THAI_CER)
    cells = [
        (b.metadata["row"], b.metadata["col"]) for b in document.blocks if b.kind == "table_cell"
    ]
    assert cells == [("0", "0"), ("0", "1"), ("1", "0"), ("1", "1"), ("2", "0"), ("2", "1")]


def test_english_image_is_read_exactly() -> None:
    data = (FIXTURES / "ocr_en.jpg").read_bytes()

    document = read_image(data, _engine(), get_profile("en"), max_pixels=10**8)

    assert [b.text for b in document.blocks] == _reference(build_fixtures.EN_POLICY)
    kinds = [b.kind for b in document.blocks]
    assert kinds[0] == "heading"
    assert kinds.count("clause") == 2
    assert kinds.count("table_cell") == 6


def test_scanned_thai_pdf_and_a_scanned_page_in_a_text_pdf() -> None:
    engine = _engine()
    scanned = DocumentSource(
        FIXTURES / "scanned_th.pdf", prefer_docling=False, ocr=engine, language=get_profile("th")
    ).load()
    _check([b.text for b in scanned.blocks], _reference(build_fixtures.TH_POLICY), MAX_THAI_CER)

    mixed = DocumentSource(
        FIXTURES / "mixed_en.pdf", prefer_docling=False, ocr=engine, language=get_profile("en")
    ).load()
    assert mixed.blocks[-1].text == build_fixtures.ENDORSEMENT_EN
    assert mixed.blocks[-1].metadata["page"] == "2"
