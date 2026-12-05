from __future__ import annotations

from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from hms.errors import PermissionDenied, ValidationError
from hms.extraction import extract_document, parse_findings
from hms.files import store_file, validate_upload
from hms.models import ProcessingStatus, ReportObservation, ReviewStatus
from hms.services.access import can_view_report, request_relationship, resolve_relationship
from hms.services.reports import finalize_report_review, read_report_bytes, upload_report


def _pdf_bytes(text: str, pages: int = 1) -> bytes:
    import fitz

    doc = fitz.open()
    for i in range(pages):
        page = doc.new_page()
        page.insert_text((72, 72), f"{text} page {i+1}")
    data = doc.tobytes()
    doc.close()
    return data


def test_upload_validation(settings):
    with pytest.raises(ValidationError):
        validate_upload(settings, "x.exe", b"MZ")
    with pytest.raises(ValidationError):
        validate_upload(settings, "x.pdf", b"")
    data = _pdf_bytes("ok")
    mime = validate_upload(settings, "lab.pdf", data)
    assert mime == "application/pdf"
    path, mime, digest = store_file(settings, 1, "lab.pdf", data)
    assert path.exists()
    assert ".." not in path.name
    assert digest


def test_pdf_text_and_parsing(tmp_path, settings):
    data = _pdf_bytes("Hemoglobin 13.5 g/dL 12-16")
    path = tmp_path / "a.pdf"
    path.write_bytes(data)
    result = extract_document(path, "application/pdf", None)
    assert result.method == "pdf_text"
    assert "Hemoglobin" in result.text
    findings = parse_findings("Hemoglobin 13.5 g/dL 12-16")
    assert findings and findings[0].test_name.startswith("Hemoglobin")
    assert findings[0].value_text == "13.5"


def test_short_pdf_text_layer_does_not_trigger_ocr(tmp_path, monkeypatch):
    path = tmp_path / "short.pdf"
    path.write_bytes(_pdf_bytes("Date 2026-10-27"))
    monkeypatch.setattr("hms.extraction.tesseract_available", lambda cmd: True)
    monkeypatch.setattr("hms.extraction.ocr_pdf_pages", lambda *args, **kwargs: pytest.fail("OCR should not run"))
    result = extract_document(path, "application/pdf", None)
    assert result.method == "pdf_text"
    assert result.text == "Date 2026-10-27 page 1"


def test_scanned_pdf_uses_mocked_ocr_and_missing_tesseract_is_noted(tmp_path, monkeypatch):
    import fitz

    path = tmp_path / "scan.pdf"
    doc = fitz.open()
    doc.new_page()
    path.write_bytes(doc.tobytes())
    doc.close()
    monkeypatch.setattr("hms.extraction.tesseract_available", lambda cmd: True)
    monkeypatch.setattr("hms.extraction.ocr_pdf_pages", lambda *args, **kwargs: ("Glucose 95 mg/dL", 1))
    result = extract_document(path, "application/pdf", None)
    assert result.method == "pdf_ocr"
    assert "Glucose" in result.text
    monkeypatch.setattr("hms.extraction.tesseract_available", lambda cmd: False)
    missing = extract_document(path, "application/pdf", None)
    assert missing.method == "pdf_text"
    assert any("Tesseract is not installed" in note for note in missing.notes)


def test_multipage_and_failure(tmp_path):
    data = _pdf_bytes("Glucose 95 mg/dL", pages=3)
    path = tmp_path / "m.pdf"
    path.write_bytes(data)
    result = extract_document(path, "application/pdf", None)
    assert result.page_count == 3
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"this is not a pdf")
    failed = extract_document(bad, "application/pdf", None)
    assert failed.method in {"failed", "pdf_text"}


def test_ocr_image_mocked(tmp_path, monkeypatch):
    img_path = tmp_path / "scan.png"
    Image.new("RGB", (40, 20), "white").save(img_path)

    def fake_ocr(image, cmd):
        return "Glucose 101 mg/dL"

    monkeypatch.setattr("hms.extraction.tesseract_available", lambda cmd: True)
    monkeypatch.setattr("hms.extraction._ocr_image", fake_ocr)
    result = extract_document(img_path, "image/png", "tesseract")
    assert result.method == "image_ocr"
    assert "101" in result.text


def test_upload_process_review_and_unauthorized_download(ctx):
    session, settings = ctx["session"], ctx["settings"]
    report = upload_report(
        session, ctx["patient_user"], settings, patient_id=ctx["patient"].id,
        filename="lab.pdf", data=_pdf_bytes("Glucose 95 mg/dL"), report_type="laboratory",
    )
    assert report.processing_status == ProcessingStatus.EXTRACTED
    assert report.clinical_review_status != ReviewStatus.CLINICALLY_REVIEWED
    rows = list(session.query(ReportObservation).filter_by(report_id=report.id))
    assert rows
    with pytest.raises(PermissionDenied):
        read_report_bytes(session, ctx["doctor_user"], report.id)
    req = request_relationship(session, ctx["patient_user"], doctor_id=ctx["doctor"].id)
    resolve_relationship(session, ctx["doctor_user"], req.id, True)
    from hms.services.access import grant_report_access

    grant_report_access(session, ctx["patient_user"], doctor_id=ctx["doctor"].id, report_id=report.id, duration="7 days")
    rec, data = read_report_bytes(session, ctx["doctor_user"], report.id)
    assert data.startswith(b"%PDF")
    finalize_report_review(session, ctx["doctor_user"], report.id, [rows[0].id])
    session.refresh(report)
    assert report.clinical_review_status == ReviewStatus.CLINICALLY_REVIEWED
    original = Path(report.stored_path)
    assert original.exists()


def test_missing_tesseract_does_not_crash(tmp_path, monkeypatch):
    img_path = tmp_path / "scan.png"
    Image.new("RGB", (40, 20), "white").save(img_path)
    monkeypatch.setattr("hms.extraction.tesseract_available", lambda cmd: False)
    result = extract_document(img_path, "image/png", None)
    assert result.method == "image_ocr"
    assert result.notes
