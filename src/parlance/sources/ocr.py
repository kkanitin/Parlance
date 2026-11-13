"""OCR for scanned PDF pages and page images (PAR-104).

An `OcrEngine` turns one page image into text boxes; `layout_blocks` turns those into
`Block`s the rest of the pipeline already handles, so a scan goes through the same
PDF → DOCX path (`documents/docx_builder.py`) as a text PDF.

Layout from boxes alone (no ruling lines, no fonts). Distances are in multiples of the
page's median line height; the thresholds were set on the fixtures' real RapidOCR
output (`tests/fixtures/documents`, 200 and 300 dpi), where paragraph gaps (0.34 to
0.55) overlap the line spacing inside a paragraph, so the rules prefer splitting:

- Boxes whose vertical middles fall in one row are a row; neighbours closer than
  ``WORD_GAP`` are one line (engines often box single words). A row with two or more
  lines is a table row, and consecutive table rows form one table.
- A line that overlaps the bottom of a table row (gap under ``CELL_GAP``) and starts
  inside one of its columns continues that cell (a wrapped cell).
- A line continues the paragraph above only if that line ran to the right margin,
  the gap is under ``PARAGRAPH_GAP``, the indent and height match, and it does not
  start with a clause number. Otherwise it is its own block (over-splitting costs a
  little context; a wrong merge mixes two clauses).
- A single line ``HEADING_HEIGHT`` times taller than the median is a heading (Thai
  body lines run up to 1.2 because of their marks).
- Every block carries ``metadata["ocr"] = "true"`` and its page number.

The engine is chosen by `build_ocr_engine`: RapidOCR (``uv sync --extra ocr``,
onnxruntime, no torch) unless ``PARLANCE_OCR=off``. Which model reads which language
comes from the language profile's ``ocr_script``, never a language code.
"""

import logging
import statistics
import struct
import threading
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar, Protocol

from parlance.config import Settings
from parlance.corpus.extraction import join_lines
from parlance.profiles import LanguageProfile
from parlance.sources.base import (
    CLAUSE_NUMBER,
    Block,
    BlockKind,
    Document,
    DocumentSourceError,
)

logger = logging.getLogger(__name__)

OCR_KEY = "ocr"  # Block.metadata key set on every block read by OCR
OCR_SETUP_HINT = "install OCR with `uv sync --extra ocr`"

# In multiples of the page's median line height (see the module docstring).
WORD_GAP = 0.5  # boxes closer than this on one row are one line
CELL_GAP = 0.3  # a wrapped cell line starts less than this under its row
PARAGRAPH_GAP = 0.4  # a wrapped paragraph line starts less than this under the last
COLUMN_TOLERANCE = 0.5  # a line may start this far left of its column's edge
HEADING_HEIGHT = 1.25
FULL_LINE = 0.85  # a line reaching this share of the page's right edge ran to the margin


class OcrUnavailableError(DocumentSourceError):
    """OCR is needed (an image, a scanned page) but no engine is installed or on."""


class OcrEngineError(OcrUnavailableError):
    """The OCR engine is installed but failed (models missing, download, runtime)."""


class ImageTooLargeError(DocumentSourceError):
    """An image with more pixels than the limit (checked before decoding)."""


@dataclass(frozen=True)
class OcrLine:
    """One recognised line (or word) and its box in image pixels."""

    text: str
    left: float
    top: float
    right: float
    bottom: float

    @property
    def height(self) -> float:
        return self.bottom - self.top


class OcrEngine(Protocol):
    """Reads one page image (PNG or JPEG bytes) in a script ("thai", "latin")."""

    name: str

    def read(self, image: bytes, script: str) -> list[OcrLine]:
        """Recognised boxes in any order (layout_blocks sorts them)."""
        ...


@dataclass
class _Table:
    columns: list[float]  # left edge of each column
    rows: list[dict[int, str]] = field(default_factory=list)
    bottom: float = 0.0


def layout_blocks(
    lines: Sequence[OcrLine], profile: LanguageProfile, *, page: int, first_table: int = 0
) -> list[Block]:
    """Blocks in reading order from one page's OCR boxes (see the module docstring)."""
    cleaned = [
        OcrLine(profile.fix_ocr_text(" ".join(line.text.split())), *_box(line))
        for line in lines
        if line.text.strip()
    ]
    if not cleaned:
        return []
    median = statistics.median(line.height for line in cleaned) or 1.0
    right_margin = max(line.right for line in cleaned)
    blocks: list[Block] = []
    table: _Table | None = None
    tables = first_table
    paragraph: list[OcrLine] = []

    def close_paragraph() -> None:
        if paragraph:
            blocks.append(_paragraph_block(paragraph, median, page))
            paragraph.clear()

    def close_table() -> None:
        nonlocal table, tables
        if table is not None:
            blocks.extend(_table_blocks(table, tables, page))
            tables += 1
            table = None

    for row in _rows(cleaned, median):
        if len(row) >= 2:
            close_paragraph()
            if table is None or row[0].top - table.bottom > median:
                close_table()
                table = _Table(columns=[line.left for line in row])
            if len(row) > len(table.columns):
                table.columns = [line.left for line in row]
            cells: dict[int, str] = {}
            for line in row:
                column = _column(table.columns, line.left, median)
                cells[column] = (
                    join_lines([cells[column], line.text]) if column in cells else line.text
                )
            table.rows.append(cells)
            table.bottom = max(line.bottom for line in row)
            continue
        line = row[0]
        if table is not None and _wraps_cell(table, line, median):
            column = _column(table.columns, line.left, median)
            table.rows[-1][column] = join_lines([table.rows[-1][column], line.text])
            table.bottom = max(table.bottom, line.bottom)
            continue
        close_table()
        if paragraph and not _continues(paragraph[-1], line, median, right_margin):
            close_paragraph()
        paragraph.append(line)
    close_paragraph()
    close_table()
    return blocks


def _box(line: OcrLine) -> tuple[float, float, float, float]:
    return line.left, line.top, line.right, line.bottom


def _rows(lines: list[OcrLine], median: float) -> list[list[OcrLine]]:
    """Boxes grouped into rows top to bottom, left to right, close words joined."""
    rows: list[list[OcrLine]] = []
    for line in sorted(lines, key=lambda item: (item.top + item.bottom) / 2):
        middle = (line.top + line.bottom) / 2
        if rows and min(i.top for i in rows[-1]) <= middle <= max(i.bottom for i in rows[-1]):
            rows[-1].append(line)
        else:
            rows.append([line])
    return [_join_words(sorted(row, key=lambda item: item.left), median) for row in rows]


def _join_words(row: list[OcrLine], median: float) -> list[OcrLine]:
    joined = [row[0]]
    for line in row[1:]:
        last = joined[-1]
        if line.left - last.right < WORD_GAP * median:
            joined[-1] = OcrLine(
                f"{last.text} {line.text}",
                last.left,
                min(last.top, line.top),
                max(last.right, line.right),
                max(last.bottom, line.bottom),
            )
        else:
            joined.append(line)
    return joined


def _column(columns: list[float], left: float, median: float) -> int:
    """The last column whose left edge is at or before ``left`` (with some tolerance)."""
    reach = left + COLUMN_TOLERANCE * median
    candidates = [index for index, edge in enumerate(columns) if edge <= reach]
    if candidates:
        return candidates[-1]
    return min(range(len(columns)), key=lambda index: abs(columns[index] - left))


def _wraps_cell(table: _Table, line: OcrLine, median: float) -> bool:
    """A line overlapping the bottom of the last row, starting inside one of its cells."""
    if line.top - table.bottom >= CELL_GAP * median:
        return False
    column = _column(table.columns, line.left, median)
    edge = table.columns[column]
    return column in table.rows[-1] and line.left >= edge - COLUMN_TOLERANCE * median


def _continues(previous: OcrLine, line: OcrLine, median: float, right_margin: float) -> bool:
    return (
        previous.right >= FULL_LINE * right_margin
        and line.top - previous.bottom < PARAGRAPH_GAP * median
        and abs(line.left - previous.left) < median
        and abs(line.height - previous.height) < 0.3 * median
        and not CLAUSE_NUMBER.match(line.text)
    )


def _paragraph_block(lines: list[OcrLine], median: float, page: int) -> Block:
    text = join_lines([line.text for line in lines])
    kind: BlockKind = "paragraph"
    if CLAUSE_NUMBER.match(text):
        kind = "clause"
    elif len(lines) == 1 and lines[0].height >= HEADING_HEIGHT * median:
        kind = "heading"
    return Block(kind=kind, text=text, metadata={"page": str(page), OCR_KEY: "true"})


def _table_blocks(table: _Table, number: int, page: int) -> list[Block]:
    return [
        Block(
            kind="table_cell",
            text=text,
            metadata={
                "page": str(page),
                OCR_KEY: "true",
                "table": str(number),
                "row": str(row_index),
                "col": str(column),
            },
        )
        for row_index, row in enumerate(table.rows)
        for column, text in sorted(row.items())
    ]


def with_headings(blocks: list[Block]) -> list[Block]:
    """Fill heading paths (flat, as the Docling path does) for blocks laid out from OCR."""
    headings: list[str] = []
    out = []
    for block in blocks:
        if block.kind in ("title", "heading"):
            headings = [block.text]
        out.append(block.model_copy(update={"path": list(headings)}))
    return out


# --- Images ----------------------------------------------------------------------------


def image_size(data: bytes) -> tuple[int, int]:
    """Width and height from a PNG or JPEG header, without decoding the image."""
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        width, height = struct.unpack(">II", data[16:24])
        return int(width), int(height)
    if data.startswith(b"\xff\xd8"):
        index = 2
        while index + 9 < len(data):
            if data[index] != 0xFF:
                index += 1
                continue
            marker = data[index + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                index += 2
                continue
            (length,) = struct.unpack(">H", data[index + 2 : index + 4])
            # SOF0..SOF15 except DHT (C4), JPG (C8) and DAC (CC) carry the frame size.
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                height, width = struct.unpack(">HH", data[index + 5 : index + 9])
                return int(width), int(height)
            index += 2 + length
    raise DocumentSourceError("not a readable PNG or JPEG image")


def read_image(
    data: bytes,
    engine: OcrEngine | None,
    profile: LanguageProfile,
    *,
    max_pixels: int,
    name: str = "<image>",
) -> Document:
    """One page image (PNG or JPEG) read by OCR into a `Document`.

    The pixel count is checked from the header first, so a huge image is refused
    before it is decoded.
    """
    width, height = image_size(data)
    if width * height > max_pixels:
        raise ImageTooLargeError(
            f"the image is {width}x{height} pixels ({width * height / 1e6:.0f} MP); "
            f"the limit is {max_pixels / 1e6:.0f} MP"
        )
    if engine is None:
        raise OcrUnavailableError(f"an image needs OCR; {OCR_SETUP_HINT}")
    lines = engine.read(data, profile.ocr_script)
    return Document(blocks=with_headings(layout_blocks(lines, profile, page=1)), source_name=name)


# --- RapidOCR ----------------------------------------------------------------------------


class RapidOcrEngine:
    """RapidOCR on onnxruntime (``uv sync --extra ocr``); models load on first use.

    RapidOCR picks each model from (language, version, size) and downloads it on first
    use, into ``models_dir`` when given (RapidOCR's ``Global.model_root_dir``; fill it
    once with `prepare`, e.g. ``parlance download-ocr-models``, then it works offline)
    or into its package directory. One recogniser per script. Any engine failure (a
    download, a missing model, onnxruntime) is an `OcrEngineError`; only its type is
    logged, since messages can carry paths or URLs.
    """

    name = "rapidocr"

    # script -> RapidOCR (LangRec, OCRVersion, ModelType) names for the recogniser.
    RECOGNISERS: ClassVar[dict[str, tuple[str, str, str]]] = {
        "thai": ("TH", "PPOCRV5", "MOBILE"),
        "latin": ("CH", "PPOCRV6", "SMALL"),  # the CH models read Latin script well
    }

    def __init__(self, models_dir: Path | None = None) -> None:
        self._models_dir = models_dir
        self._engines: dict[str, Any] = {}
        self._lock = threading.Lock()

    def prepare(self, scripts: Sequence[str] = ("thai", "latin")) -> None:
        """Load (and download, if missing) the models for ``scripts`` now."""
        with self._lock:
            for script in scripts:
                self._engine(script)

    def read(self, image: bytes, script: str) -> list[OcrLine]:
        with self._lock:  # one page at a time per engine; sessions are not shared safely
            engine = self._engine(script)
            try:
                result = engine(image)
            except Exception as exc:  # onnxruntime and image decoding raise many types
                logger.error("OCR failed: %s", type(exc).__name__)
                raise OcrEngineError(f"the OCR engine failed ({type(exc).__name__})") from exc
        boxes = result.boxes if result.boxes is not None else []
        lines = []
        for box, text in zip(boxes, result.txts or (), strict=False):
            xs = [float(point[0]) for point in box]
            ys = [float(point[1]) for point in box]
            lines.append(OcrLine(str(text), min(xs), min(ys), max(xs), max(ys)))
        return lines

    def _engine(self, script: str) -> Any:
        if script not in self.RECOGNISERS:
            raise OcrUnavailableError(f"no OCR model for the {script!r} script")
        if script not in self._engines:
            try:
                self._engines[script] = self._build(script)
            except Exception as exc:  # download timeouts, missing files, onnxruntime
                logger.error("OCR engine could not start: %s", type(exc).__name__)
                raise OcrEngineError(
                    f"the OCR engine could not start ({type(exc).__name__}); "
                    "its models may be missing: see PARLANCE_OCR_MODELS_DIR"
                ) from exc
        return self._engines[script]

    def _build(self, script: str) -> Any:
        import rapidocr  # noqa: PLC0415

        language, version, size = self.RECOGNISERS[script]
        params: dict[str, Any] = {
            "Det.engine_type": rapidocr.EngineType.ONNXRUNTIME,
            "Det.lang_type": rapidocr.LangDet.CH,
            "Det.model_type": rapidocr.ModelType.MOBILE,
            "Det.ocr_version": rapidocr.OCRVersion.PPOCRV5,
            "Rec.engine_type": rapidocr.EngineType.ONNXRUNTIME,
            "Rec.lang_type": getattr(rapidocr.LangRec, language),
            "Rec.ocr_version": getattr(rapidocr.OCRVersion, version),
            "Rec.model_type": getattr(rapidocr.ModelType, size),
            "Global.use_cls": False,  # scans are upright; rotated pages are not handled
        }
        if self._models_dir is not None:
            self._models_dir.mkdir(parents=True, exist_ok=True)
            params["Global.model_root_dir"] = str(self._models_dir)
        return rapidocr.RapidOCR(params=params)


def build_ocr_engine(settings: Settings) -> OcrEngine | None:
    """RapidOCR when installed and not turned off (``PARLANCE_OCR=off``), else None."""
    if settings.ocr == "off":
        return None
    try:
        import rapidocr  # noqa: F401, PLC0415
    except ImportError:
        return None
    return RapidOcrEngine(settings.ocr_models_dir)
