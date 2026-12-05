from __future__ import annotations

import difflib
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from hms.audit import log_access, log_audit
from hms.codes import unique_code
from hms.config import Settings
from hms.errors import PermissionDenied, ValidationError
from hms.extraction import extract_document
from hms.files import store_file
from hms.models import (
    CanonicalReassignmentHistory,
    DuplicateCandidateStatus,
    DuplicateMatchTier,
    DuplicateWarningLevel,
    EmergencyAccessGrant,
    MedicalReport,
    ObservationSource,
    Patient,
    ProcessingStatus,
    ReportDuplicateCandidate,
    ReportExtraction,
    ReportObservation,
    ReportReviewHistory,
    ReviewStatus,
    Role,
    User,
)
from hms.services.auth import require_approved_doctor, require_patient, require_user
from hms.services import access as access_svc
from hms.services.health import current_version, record_observation, trigger_critical_escalation


def _can_upload(session: Session, user: User, patient_id: int) -> None:
    actor = require_user(session, user.id)
    patient = session.get(Patient, patient_id)
    if patient is None:
        raise ValidationError("Patient not found.")
    if actor.role == Role.PATIENT:
        if patient.user_id != actor.id:
            raise PermissionDenied("Cannot upload for another patient.")
        return
    if actor.role == Role.DOCTOR:
        doctor = require_approved_doctor(session, actor)
        if access_svc.active_relationship(session, doctor.id, patient_id) is None:
            raise PermissionDenied("Doctor is not authorized for this patient.")
        return
    raise PermissionDenied("Administrators cannot upload clinical reports.")


def upload_report(
    session: Session,
    user: User,
    settings: Settings,
    *,
    patient_id: int,
    filename: str,
    data: bytes,
    report_type: str,
    share_with_doctor_ids: list[int] | None = None,
    share_duration: str | None = None,
    sensitivity: str = "standard",
) -> MedicalReport:
    actor = require_user(session, user.id)
    _can_upload(session, actor, patient_id)
    if sensitivity not in {"standard", "restricted", "highly_restricted"}:
        raise ValidationError("Choose a supported record sensitivity.")
    share_ids = list(dict.fromkeys(share_with_doctor_ids or []))
    if share_ids and share_duration is None:
        raise ValidationError("Choose an access duration for upload-time sharing.")
    report_type = (report_type or "other").strip().lower()
    stored, mime, digest = store_file(settings, patient_id, filename, data)
    report = MedicalReport(
        report_code=unique_code(session, MedicalReport, "report_code", "RPT"),
        patient_id=patient_id,
        uploader_user_id=actor.id,
        original_filename=filename,
        stored_path=str(stored),
        mime_type=mime,
        file_size=len(data),
        file_hash=digest,
        report_type=report_type,
        sensitivity=sensitivity,
        processing_status=ProcessingStatus.PENDING,
        clinical_review_status=ReviewStatus.SUBMITTED,
    )
    session.add(report)
    session.flush()
    for did in share_ids:
        access_svc.grant_report_access(
            session, user, doctor_id=did, report_id=report.id,
            source="upload_share_explicit", duration=share_duration,
        )
    log_access(session, actor_user_id=actor.id, action="report.upload", patient_id=patient_id, report_id=report.id)
    # A doctor may process the file they submitted, but duplicate matching reads the
    # patient's other private reports and therefore remains patient-side only.
    _process_report(session, settings, report.id, detect_duplicates=actor.role == Role.PATIENT)
    return report


def _process_report(session: Session, settings: Settings, report_id: int, *, detect_duplicates: bool) -> MedicalReport:
    report = session.get(MedicalReport, report_id)
    if report is None:
        raise ValidationError("Report not found.")
    report.processing_status = ProcessingStatus.PROCESSING
    session.flush()
    path = Path(report.stored_path)
    if not path.exists():
        report.processing_status = ProcessingStatus.FAILED
        report.processing_error = "Stored file is missing."
        return report
    result = extract_document(path, report.mime_type, settings.tesseract_cmd)
    if result.method == "failed":
        report.processing_status = ProcessingStatus.FAILED
        report.processing_error = "Extraction failed."
    else:
        report.processing_status = ProcessingStatus.EXTRACTED
        report.processing_error = None
    extraction = ReportExtraction(
        report_id=report.id,
        method=result.method,
        extracted_text=result.text or None,
        page_count=result.page_count,
        tesseract_available=result.tesseract_available,
        notes="; ".join(result.notes) if result.notes else None,
    )
    session.add(extraction)
    session.flush()
    for finding in result.findings:
        session.add(
            ReportObservation(
                report_id=report.id,
                extraction_id=extraction.id,
                test_name=finding.test_name,
                value_text=finding.value_text,
                unit=finding.unit,
                reference_range=finding.reference_range,
                source_snippet=finding.source_snippet,
                is_critical=finding.is_critical,
                critical_indicator=finding.critical_indicator,
            )
        )
    session.add(
        ReportReviewHistory(
            report_id=report.id,
            actor_user_id=report.uploader_user_id,
            from_status=None,
            to_status=report.processing_status.value,
            note="processing",
        )
    )
    if detect_duplicates:
        _detect_and_record_duplicates(session, report, result.text)
    return report


def _detect_and_record_duplicates(
    session: Session,
    new_report: MedicalReport,
    extracted_text: str | None = None,
) -> list[ReportDuplicateCandidate]:
    candidates: list[ReportDuplicateCandidate] = []
    other_reports = list(
        session.scalars(
            select(MedicalReport).where(
                MedicalReport.patient_id == new_report.patient_id,
                MedicalReport.id != new_report.id,
            )
        )
    )
    for other in other_reports:
        # Check Tier 1: SHA-256 exact match
        if other.file_hash == new_report.file_hash:
            candidate = ReportDuplicateCandidate(
                new_report_id=new_report.id,
                existing_report_id=other.id,
                match_tier=DuplicateMatchTier.EXACT_HASH,
                similarity_score=1.0,
                warning_level=DuplicateWarningLevel.LEVEL_1_EXACT,
                rationale="Identical SHA-256 cryptographic file digest (100% binary match).",
            )
            session.add(candidate)
            candidates.append(candidate)
            new_report.duplicate_status = "duplicate_detected"
            continue

        # Check Tier 2: Content similarity
        other_extraction = session.scalar(
            select(ReportExtraction)
            .where(ReportExtraction.report_id == other.id)
            .order_by(ReportExtraction.created_at.desc())
        )
        score = 0.0
        if extracted_text and other_extraction and other_extraction.extracted_text:
            text_a = extracted_text.strip().lower()
            text_b = other_extraction.extracted_text.strip().lower()
            score = difflib.SequenceMatcher(None, text_a, text_b).ratio()

        if score >= 0.85:
            candidate = ReportDuplicateCandidate(
                new_report_id=new_report.id,
                existing_report_id=other.id,
                match_tier=DuplicateMatchTier.CONTENT_SIMILARITY,
                similarity_score=round(score, 3),
                warning_level=DuplicateWarningLevel.LEVEL_2_HIGH,
                rationale=f"High document text similarity ({score:.1%}) on same patient.",
            )
            session.add(candidate)
            candidates.append(candidate)
            new_report.duplicate_status = "duplicate_suspected"
        elif score >= 0.60 or (
            new_report.report_type == other.report_type
            and new_report.report_date
            and new_report.report_date == other.report_date
        ):
            candidate = ReportDuplicateCandidate(
                new_report_id=new_report.id,
                existing_report_id=other.id,
                match_tier=DuplicateMatchTier.METADATA_OVERLAP,
                similarity_score=round(score, 3),
                warning_level=DuplicateWarningLevel.LEVEL_3_POSSIBLE,
                rationale=f"Potential overlap/amendment with matching metadata and {score:.1%} content similarity.",
            )
            session.add(candidate)
            candidates.append(candidate)
            if not new_report.duplicate_status:
                new_report.duplicate_status = "overlap_possible"

    session.flush()
    return candidates


def flag_report_observation(session: Session, user: User, report_observation_id: int) -> ReportObservation:
    row = session.get(ReportObservation, report_observation_id)
    if row is None:
        raise ValidationError("Extracted observation not found.")
    report = session.get(MedicalReport, row.report_id)
    access_svc.assert_can_view_report(session, user, report)
    patient = session.get(Patient, report.patient_id)
    if user.role != Role.PATIENT or patient.user_id != user.id:
        raise PermissionDenied("Only the patient can flag extraction errors.")
    row.flagged = True
    report.clinical_review_status = ReviewStatus.REQUIRES_CORRECTION
    session.flush()
    return row


def finalize_report_review(session: Session, user: User, report_id: int, accept_ids: list[int]) -> MedicalReport:
    require_approved_doctor(session, user)
    report = session.get(MedicalReport, report_id)
    if report is None:
        raise ValidationError("Report not found.")
    access_svc.assert_can_view_report(session, user, report)
    rows = list(session.scalars(select(ReportObservation).where(ReportObservation.report_id == report_id)))
    accepted = set(accept_ids)
    for row in rows:
        if row.id in accepted and not row.flagged:
            row.confirmed = True
            numeric = None
            try:
                if row.value_text:
                    numeric = float(row.value_text)
            except ValueError:
                numeric = None
            lower = row.test_name.lower()
            if "hba1c" in lower:
                type_code = "hba1c"
            elif "glucose" in lower:
                type_code = "glucose"
            elif "weight" in lower:
                type_code = "weight"
            elif "height" in lower:
                type_code = "height"
            else:
                type_code = "lab_result"
            payload = {"test_name": row.test_name, "source_snippet": row.source_snippet}
            if type_code == "glucose":
                payload["kind"] = "random"
            obs = record_observation(
                session,
                user,
                patient_id=report.patient_id,
                type_code=type_code,
                measurement_at=datetime.combine(report.report_date, datetime.min.time()) if report.report_date else report.uploaded_at,
                value_numeric=numeric if type_code != "lab_result" else numeric,
                value_text=row.value_text,
                unit=row.unit,
                payload=payload,
                source=ObservationSource.REPORT_EXTRACTION,
                source_report_id=report.id,
            )
            v = current_version(session, user, obs.id)
            if v and row.reference_range:
                v.reference_range = row.reference_range
            if row.is_critical:
                obs.is_critical = True
                trigger_critical_escalation(session, obs, f"Critical finding from {report.report_code}: {row.test_name} ({row.value_text} {row.unit or ''})")
        else:
            row.confirmed = False
    previous = report.clinical_review_status.value
    report.clinical_review_status = ReviewStatus.CLINICALLY_REVIEWED
    session.add(
        ReportReviewHistory(
            report_id=report.id,
            actor_user_id=user.id,
            from_status=previous,
            to_status=report.clinical_review_status.value,
            note="doctor_finalized",
        )
    )
    log_audit(session, action="report.review", actor_user_id=user.id, entity_type="report", entity_id=report.id)
    session.flush()
    return report


def read_report_bytes(session: Session, user: User, report_id: int) -> tuple[MedicalReport, bytes]:
    report = session.get(MedicalReport, report_id)
    if report is None:
        raise ValidationError("Report not found.")
    access_svc.assert_can_view_report(session, user, report)
    if report.sensitivity in {"restricted", "highly_restricted"}:
        from hms.services.sensitivity import has_restricted_access
        doctor = access_svc._doctor_for(session, user)
        if doctor:
            has_restricted_access(session, doctor.id, report.patient_id, "medical_report", report.id,
                                  record_audit=True)
    path = Path(report.stored_path)
    if not path.exists():
        raise ValidationError("Stored file is missing.")
    log_access(session, actor_user_id=user.id, action="report.view", patient_id=report.patient_id, report_id=report.id)
    doctor = access_svc._doctor_for(session, user)
    if doctor:
        grants = session.scalars(select(EmergencyAccessGrant).where(
            EmergencyAccessGrant.doctor_id == doctor.id,
            EmergencyAccessGrant.patient_id == report.patient_id,
            EmergencyAccessGrant.revoked_at.is_(None),
            EmergencyAccessGrant.expires_at > datetime.utcnow(),
        ))
        for grant in grants:
            try:
                scope = access_svc._validate_emergency_scope(session, report.patient_id, grant.approved_scope)
            except ValidationError:
                continue
            if scope["all_reports"] or report.id in scope["report_ids"]:
                access_svc.record_emergency_disclosure(session, user, grant, "report", report.id)
                break
    return report, path.read_bytes()


def list_patient_reports(session: Session, user: User, patient_id: int) -> list[MedicalReport]:
    actor = require_user(session, user.id)
    rows = list(
        session.scalars(
            select(MedicalReport).where(MedicalReport.patient_id == patient_id).order_by(MedicalReport.uploaded_at.desc())
        )
    )
    return [r for r in rows if access_svc.can_view_report(session, actor, r)]


def list_duplicate_candidates_for_report(
    session: Session,
    user: User,
    report_id: int,
) -> list[ReportDuplicateCandidate]:
    report = session.get(MedicalReport, report_id)
    if not report:
        return []
    access_svc.assert_can_view_report(session, user, report)
    return list(
        session.scalars(
            select(ReportDuplicateCandidate)
            .where(
                (ReportDuplicateCandidate.new_report_id == report_id)
                | (ReportDuplicateCandidate.existing_report_id == report_id)
            )
            .order_by(ReportDuplicateCandidate.similarity_score.desc())
        )
    )


def set_canonical_report(
    session: Session,
    doctor_user: User,
    *,
    canonical_report_id: int,
    subordinate_report_ids: list[int],
    decision_type: str = "confirmed_duplicate",
    rationale: str = "",
) -> MedicalReport:
    require_approved_doctor(session, doctor_user)
    canonical = session.get(MedicalReport, canonical_report_id)
    if not canonical:
        raise ValidationError("Canonical report not found.")
    access_svc.assert_can_view_report(session, doctor_user, canonical)
    canonical.is_canonical = True
    canonical.duplicate_status = "canonical_master"

    status_enum = (
        DuplicateCandidateStatus.CONFIRMED_DUPLICATE
        if decision_type == "confirmed_duplicate"
        else DuplicateCandidateStatus.CONFIRMED_AMENDMENT
    )
    for sid in subordinate_report_ids:
        sub = session.get(MedicalReport, sid)
        if sub and sub.patient_id == canonical.patient_id:
            sub.is_canonical = False
            sub.canonical_report_id = canonical.id
            sub.duplicate_status = decision_type

            candidates = list(
                session.scalars(
                    select(ReportDuplicateCandidate).where(
                        ((ReportDuplicateCandidate.new_report_id == sid) & (ReportDuplicateCandidate.existing_report_id == canonical.id))
                        | ((ReportDuplicateCandidate.new_report_id == canonical.id) & (ReportDuplicateCandidate.existing_report_id == sid))
                    )
                )
            )
            for c in candidates:
                c.status = status_enum
                c.rationale = rationale

    session.flush()
    log_audit(
        session,
        action="report.canonical.designate",
        actor_user_id=doctor_user.id,
        entity_type="report",
        entity_id=canonical.id,
        details={"subordinates": subordinate_report_ids, "decision": decision_type, "rationale": rationale},
    )
    return canonical


def reassign_canonical_report(
    session: Session,
    doctor_user: User,
    *,
    previous_canonical_id: int,
    new_canonical_id: int,
    rationale: str,
) -> CanonicalReassignmentHistory:
    require_approved_doctor(session, doctor_user)
    prev = session.get(MedicalReport, previous_canonical_id)
    new_rep = session.get(MedicalReport, new_canonical_id)
    if not prev or not new_rep:
        raise ValidationError("Reports not found.")
    if prev.patient_id != new_rep.patient_id:
        raise ValidationError("Reports belong to different patients.")
    access_svc.assert_can_view_report(session, doctor_user, new_rep)

    prev.is_canonical = False
    prev.canonical_report_id = new_rep.id
    prev.duplicate_status = "subordinated_revision"

    new_rep.is_canonical = True
    new_rep.canonical_report_id = None
    new_rep.duplicate_status = "canonical_master"

    subs = list(session.scalars(select(MedicalReport).where(MedicalReport.canonical_report_id == prev.id)))
    for s in subs:
        if s.id != new_rep.id:
            s.canonical_report_id = new_rep.id

    history = CanonicalReassignmentHistory(
        patient_id=prev.patient_id,
        previous_canonical_id=prev.id,
        new_canonical_id=new_rep.id,
        reassigned_by_user_id=doctor_user.id,
        rationale=rationale,
    )
    session.add(history)
    session.flush()
    log_audit(
        session,
        action="report.canonical.reassign",
        actor_user_id=doctor_user.id,
        entity_type="report",
        entity_id=new_rep.id,
        details={"previous_canonical_id": prev.id, "rationale": rationale},
    )
    return history


def get_report_comparison_data(
    session: Session,
    user: User,
    report_id_a: int,
    report_id_b: int,
) -> dict:
    rep_a = session.get(MedicalReport, report_id_a)
    rep_b = session.get(MedicalReport, report_id_b)
    if not rep_a or not rep_b:
        raise ValidationError("One or both reports not found.")
    access_svc.assert_can_view_report(session, user, rep_a)
    access_svc.assert_can_view_report(session, user, rep_b)

    ext_a = session.scalar(
        select(ReportExtraction)
        .where(ReportExtraction.report_id == rep_a.id)
        .order_by(ReportExtraction.created_at.desc())
    )
    ext_b = session.scalar(
        select(ReportExtraction)
        .where(ReportExtraction.report_id == rep_b.id)
        .order_by(ReportExtraction.created_at.desc())
    )

    obs_a = list(session.scalars(select(ReportObservation).where(ReportObservation.report_id == rep_a.id)))
    obs_b = list(session.scalars(select(ReportObservation).where(ReportObservation.report_id == rep_b.id)))

    tests_a = {o.test_name.lower(): o for o in obs_a}
    tests_b = {o.test_name.lower(): o for o in obs_b}
    all_tests = sorted(set(tests_a.keys()) | set(tests_b.keys()))

    comparison_items = []
    for t in all_tests:
        item_a = tests_a.get(t)
        item_b = tests_b.get(t)
        val_a = f"{item_a.value_text or ''} {item_a.unit or ''}".strip() if item_a else "N/A"
        val_b = f"{item_b.value_text or ''} {item_b.unit or ''}".strip() if item_b else "N/A"
        matches = val_a == val_b and val_a != "N/A"
        name = (item_a.test_name if item_a else item_b.test_name) if (item_a or item_b) else t
        comparison_items.append({
            "test_name": name,
            "value_a": val_a,
            "value_b": val_b,
            "matches": matches,
            "is_critical": bool((item_a and item_a.is_critical) or (item_b and item_b.is_critical)),
        })

    text_similarity = 0.0
    if ext_a and ext_b and ext_a.extracted_text and ext_b.extracted_text:
        text_similarity = round(
            difflib.SequenceMatcher(None, ext_a.extracted_text.lower(), ext_b.extracted_text.lower()).ratio(),
            3,
        )

    return {
        "report_a": rep_a,
        "report_b": rep_b,
        "extraction_a": ext_a,
        "extraction_b": ext_b,
        "comparison_items": comparison_items,
        "text_similarity": text_similarity,
    }

