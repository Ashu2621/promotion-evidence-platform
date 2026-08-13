import csv
import io
import re
from collections.abc import Iterable
from pathlib import PurePosixPath
from typing import Any

from docx import Document
from pypdf import PdfReader

from evidence_worker.models import ExtractionResult, SourceUnit


class ExtractionError(Exception):
    """A safe, expected extraction failure requiring human review."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _nonempty_units(lines: Iterable[str], *, kind: str) -> list[SourceUnit]:
    units: list[SourceUnit] = []
    for line_number, line in enumerate(lines, start=1):
        normalized = line.strip()
        if normalized:
            units.append(
                SourceUnit(
                    text=normalized,
                    locator={"kind": kind, "line_start": line_number, "line_end": line_number},
                )
            )
    return units


def _extract_text(content: bytes, kind: str) -> list[SourceUnit]:
    try:
        decoded = content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ExtractionError("TEXT_ENCODING_UNSUPPORTED") from exc
    return _nonempty_units(decoded.splitlines(), kind=kind)


def _extract_csv(content: bytes) -> list[SourceUnit]:
    try:
        decoded = content.decode("utf-8")
        reader = csv.DictReader(io.StringIO(decoded), strict=True)
        if not reader.fieldnames:
            raise ExtractionError("CSV_HEADER_MISSING")
        units: list[SourceUnit] = []
        for row_number, row in enumerate(reader, start=2):
            fields = [
                f"{name.strip()}: {(row.get(name) or '').strip()}"
                for name in reader.fieldnames
                if name and (row.get(name) or "").strip()
            ]
            if fields:
                units.append(
                    SourceUnit(
                        text=" | ".join(fields),
                        locator={"kind": "csv", "row_start": row_number, "row_end": row_number},
                    )
                )
        return units
    except (csv.Error, UnicodeDecodeError) as exc:
        raise ExtractionError("CSV_PARSE_FAILED") from exc


def _extract_pdf(content: bytes) -> list[SourceUnit]:
    try:
        reader = PdfReader(io.BytesIO(content), strict=False)
        if reader.is_encrypted:
            raise ExtractionError("PDF_ENCRYPTED")
        units: list[SourceUnit] = []
        for page_number, page in enumerate(reader.pages, start=1):
            page_text = page.extract_text() or ""
            for line_number, line in enumerate(page_text.splitlines(), start=1):
                normalized = line.strip()
                if normalized:
                    units.append(
                        SourceUnit(
                            text=normalized,
                            locator={
                                "kind": "pdf",
                                "page_start": page_number,
                                "page_end": page_number,
                                "line_start": line_number,
                                "line_end": line_number,
                            },
                        )
                    )
        return units
    except ExtractionError:
        raise
    except Exception as exc:
        raise ExtractionError("PDF_PARSE_FAILED") from exc


def _extract_docx(content: bytes) -> list[SourceUnit]:
    try:
        document = Document(io.BytesIO(content))
        units: list[SourceUnit] = []
        for block_number, paragraph in enumerate(document.paragraphs, start=1):
            normalized = paragraph.text.strip()
            if normalized:
                units.append(
                    SourceUnit(
                        text=normalized,
                        locator={
                            "kind": "docx",
                            "block_start": block_number,
                            "block_end": block_number,
                        },
                    )
                )
        for table_number, table in enumerate(document.tables, start=1):
            for row_number, row in enumerate(table.rows, start=1):
                cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                if cells:
                    units.append(
                        SourceUnit(
                            text=" | ".join(cells),
                            locator={
                                "kind": "docx_table",
                                "table": table_number,
                                "row_start": row_number,
                                "row_end": row_number,
                            },
                        )
                    )
        return units
    except Exception as exc:
        raise ExtractionError("DOCX_PARSE_FAILED") from exc


def _classification(artifact_type: str, units: list[SourceUnit]) -> tuple[str, float]:
    if artifact_type == "KPI_CSV":
        return "KPI_DATA", 0.98
    sample = " ".join(unit.text for unit in units[:20]).casefold()
    tokens = set(re.findall(r"[a-z0-9]+", sample))
    scores: dict[str, tuple[tuple[str, ...], float]] = {
        "PERFORMANCE_REVIEW": (("performance", "impact", "promotion", "rating"), 0.88),
        "PROJECT_EVIDENCE": (("project", "delivery", "launched", "reliability"), 0.82),
        "CUSTOMER_EVIDENCE": (("customer", "client", "adoption", "satisfaction"), 0.80),
    }
    best_name = "GENERAL_EVIDENCE"
    best_score = 0.60
    for name, (terms, confidence) in scores.items():
        matches = sum(term in tokens for term in terms)
        score = confidence + min(matches, 3) * 0.03 if matches else 0.0
        if score > best_score:
            best_name = name
            best_score = min(score, 0.97)
    return best_name, best_score


def extract_artifact(content: bytes, artifact_type: str, filename: str) -> ExtractionResult:
    suffix = PurePosixPath(filename).suffix.casefold()
    extractors: dict[str, Any] = {
        "TEXT": lambda: _extract_text(content, "text"),
        "MARKDOWN": lambda: _extract_text(content, "markdown"),
        "KPI_CSV": lambda: _extract_csv(content),
        "PDF": lambda: _extract_pdf(content),
        "DOCX": lambda: _extract_docx(content),
    }
    if artifact_type not in extractors:
        raise ExtractionError("ARTIFACT_TYPE_UNSUPPORTED")
    units = extractors[artifact_type]()
    if not units:
        raise ExtractionError("NO_EXTRACTABLE_TEXT")
    classification, confidence = _classification(artifact_type, units)
    if artifact_type == "TEXT" and suffix != ".txt":
        raise ExtractionError("ARTIFACT_EXTENSION_CHANGED")
    return ExtractionResult(
        units=units,
        classification=classification,
        classification_confidence=confidence,
    )
