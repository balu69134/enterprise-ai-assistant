"""Shared document text extraction for PDF, DOCX, XLSX, and plain-text formats."""

from __future__ import annotations

import io
from pathlib import Path

TEXT_EXTENSIONS = {
    ".txt",
    ".md",
    ".markdown",
    ".csv",
    ".json",
    ".yaml",
    ".yml",
    ".log",
    ".rst",
    ".html",
    ".xml",
}

SUPPORTED_EXTENSIONS = TEXT_EXTENSIONS | {".pdf", ".docx", ".xlsx"}


def extract_text_pages_from_bytes(
    filename: str,
    raw_bytes: bytes,
) -> list[tuple[str, str | None]]:
    """Extract `(text, page_label)` sections from PDF, DOCX, XLSX, or text bytes."""
    ext = Path(filename).suffix.lower()

    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(raw_bytes))
        pages: list[tuple[str, str | None]] = []
        for idx, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if text:
                pages.append((text, str(idx)))
        return pages

    if ext == ".docx":
        try:
            from docx import Document as DocxDocument

            doc = DocxDocument(io.BytesIO(raw_bytes))
            parts: list[str] = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
            for table in doc.tables:
                for row in table.rows:
                    cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                    if cells:
                        parts.append(" | ".join(cells))
            joined = "\n".join(parts).strip()
            return [(joined, None)] if joined else []
        except Exception:
            # Pure-stdlib OOXML fallback when lxml DLL is blocked or unavailable.
            import xml.etree.ElementTree as ET
            import zipfile

            with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                if "word/document.xml" not in zf.namelist():
                    return []
                root = ET.fromstring(zf.read("word/document.xml"))
            ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
            paragraphs: list[str] = []
            for p in root.findall(".//w:p", ns):
                runs = [t.text for t in p.findall(".//w:t", ns) if t.text]
                line = "".join(runs).strip()
                if line:
                    paragraphs.append(line)
            joined = "\n".join(paragraphs).strip()
            return [(joined, None)] if joined else []

    if ext == ".xlsx":
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
        sheets: list[tuple[str, str | None]] = []
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows_text: list[str] = []
            for row in ws.iter_rows(values_only=True):
                values = [str(v).strip() for v in row if v is not None and str(v).strip()]
                if values:
                    rows_text.append(" | ".join(values))
            if rows_text:
                sheets.append((f"Sheet: {sheet_name}\n" + "\n".join(rows_text), sheet_name))
        wb.close()
        return sheets

    if ext in TEXT_EXTENSIONS or not ext:
        text = raw_bytes.decode("utf-8", errors="ignore").strip()
        return [(text, None)] if text else []

    return []
