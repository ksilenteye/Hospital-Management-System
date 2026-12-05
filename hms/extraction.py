from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path

from PIL import Image

DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\b")
LINE_RE = re.compile(
    r"^(?P<name>[A-Za-z][A-Za-z0-9 /\-]{1,60}?)\s+(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>[A-Za-z/%µμ]+)?(?:\s*(?P<ref>\d+(?:\.\d+)?\s*-\s*\d+(?:\.\d+)?))?",
    re.MULTILINE,
)


@dataclass
class ParsedFinding:
    test_name: str
    value_text: str | None
    unit: str | None
    reference_range: str | None
    source_snippet: str
    is_critical: bool = False
    critical_indicator: str | None = None


@dataclass
class ExtractionResult:
    method: str
    text: str
    page_count: int | None
    tesseract_available: bool
    notes: list[str] = field(default_factory=list)
    findings: list[ParsedFinding] = field(default_factory=list)
    guessed_report_date: str | None = None


def tesseract_available(cmd: str | None) -> bool:
    if cmd:
        return Path(cmd).exists()
    from shutil import which

    return which("tesseract") is not None


def _ocr_image(image: Image.Image, cmd: str | None) -> str:
    import pytesseract

    if cmd:
        pytesseract.pytesseract.tesseract_cmd = cmd
    return pytesseract.image_to_string(image) or ""


def extract_pdf_text(path: Path) -> tuple[str, int]:
    import fitz

    doc = fitz.open(path)
    try:
        parts = []
        for page in doc:
            parts.append(page.get_text("text") or "")
        return "\n".join(parts), doc.page_count
    finally:
        doc.close()


def ocr_pdf_pages(path: Path, cmd: str | None, max_pages: int = 8) -> tuple[str, int]:
    import fitz

    doc = fitz.open(path)
    try:
        chunks = []
        for i, page in enumerate(doc):
            if i >= max_pages:
                break
            pix = page.get_pixmap(dpi=150)
            image = Image.open(BytesIO(pix.tobytes("png")))
            chunks.append(_ocr_image(image, cmd))
        return "\n".join(chunks), doc.page_count
    finally:
        doc.close()


def parse_findings(text: str) -> list[ParsedFinding]:
    findings: list[ParsedFinding] = []
    if not text:
        return findings
    for match in LINE_RE.finditer(text):
        name = match.group("name").strip()
        if name.lower() in {"page", "date", "name", "age", "sex"}:
            continue
        snippet = match.group(0).strip()[:400]
        is_crit = False
        indicator = None
        lower_snippet = snippet.lower()
        if any(marker in lower_snippet for marker in ["*", "critical", "panic", "alert", "hh", "ll"]):
            is_crit = True
            indicator = "CRITICAL"
        else:
            try:
                val = float(match.group("value"))
                t_lower = name.lower()
                if "glucose" in t_lower and (val < 40 or val > 400):
                    is_crit = True
                    indicator = "CRITICAL_GLUCOSE"
                elif "potassium" in t_lower and (val < 2.8 or val > 6.2):
                    is_crit = True
                    indicator = "CRITICAL_POTASSIUM"
                elif "spo2" in t_lower and val < 85:
                    is_crit = True
                    indicator = "CRITICAL_SPO2"
                elif "platelet" in t_lower and (val < 20 or val > 1000):
                    is_crit = True
                    indicator = "CRITICAL_PLATELETS"
            except (ValueError, TypeError):
                pass
        findings.append(
            ParsedFinding(
                test_name=name,
                value_text=match.group("value"),
                unit=match.group("unit"),
                reference_range=match.group("ref"),
                source_snippet=snippet,
                is_critical=is_crit,
                critical_indicator=indicator,
            )
        )
    return findings[:50]


def extract_document(path: Path, mime: str, tesseract_cmd: str | None) -> ExtractionResult:
    notes: list[str] = []
    tess = tesseract_available(tesseract_cmd)
    if tesseract_cmd:
        os.environ.setdefault("TESSDATA_PREFIX", str(Path(tesseract_cmd).parent / "tessdata"))
    text = ""
    method = "none"
    pages = None
    try:
        if mime == "application/pdf":
            text, pages = extract_pdf_text(path)
            method = "pdf_text"
            # A short text layer can still contain a complete result or date. Only
            # an empty layer is reliable evidence that this is a scanned PDF.
            if not (text or "").strip():
                notes.append("PDF has no usable text layer; OCR was attempted.")
                if tess:
                    ocr_text, pages = ocr_pdf_pages(path, tesseract_cmd)
                    if ocr_text.strip():
                        text = ocr_text
                        method = "pdf_ocr"
                    else:
                        notes.append("OCR returned no usable text.")
                else:
                    notes.append("Tesseract is not installed; scanned PDF text could not be recovered.")
        elif mime.startswith("image/"):
            method = "image_ocr"
            if tess:
                with Image.open(path) as image:
                    text = _ocr_image(image, tesseract_cmd)
            else:
                notes.append("Tesseract is not installed; image OCR was skipped.")
        else:
            notes.append("Unsupported document type for extraction.")
    except Exception as exc:  # extraction must not crash the app
        notes.append("Extraction failed.")
        return ExtractionResult(
            method="failed",
            text="",
            page_count=pages,
            tesseract_available=tess,
            notes=notes + [type(exc).__name__],
        )
    date_match = DATE_RE.search(text or "")
    return ExtractionResult(
        method=method,
        text=text.strip(),
        page_count=pages,
        tesseract_available=tess,
        notes=notes,
        findings=parse_findings(text or ""),
        guessed_report_date=date_match.group(1) if date_match else None,
    )
