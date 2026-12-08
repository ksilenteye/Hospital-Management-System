from __future__ import annotations

import re
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from hms.audit import log_audit
from hms.errors import PermissionDenied, ValidationError
from hms.models import (
    Appointment, ClinicalScribeSession, Doctor, Role, ScribeAuditEvent,
    ScribeConsent, User,
)
from hms.services.auth import require_approved_doctor


_LABELS = {
    "complaint": "presenting_complaints", "presenting complaint": "presenting_complaints",
    "presenting complaints": "presenting_complaints",
    "symptoms": "symptoms", "duration": "duration", "history": "medical_history",
    "medical history": "medical_history",
    "medication": "medication_mentions", "allergies": "allergy_mentions",
    "exam": "examination_findings", "examination": "examination_findings",
    "assessment": "assessment", "plan": "follow_up_actions", "treatment": "follow_up_actions",
    "follow-up": "follow_up_actions",
    "nursing": "nursing_task_suggestions",
}


def record_consent(session: Session, user: User, appointment_id: int, consented: bool) -> ScribeConsent:
    doctor = require_approved_doctor(session, user)
    appointment = session.get(Appointment, appointment_id)
    if not appointment or appointment.doctor_id != doctor.id or appointment.status not in {"in_progress", "completed"}:
        raise PermissionDenied("Scribe consent can only be recorded by the doctor assigned to an active encounter.")
    existing = session.scalar(select(ScribeConsent).where(
        ScribeConsent.appointment_id == appointment.id).order_by(ScribeConsent.consented_at.desc()))
    if existing and bool(existing.consented) == bool(consented) and existing.revoked_at is None:
        return existing
    row = ScribeConsent(patient_id=appointment.patient_id, appointment_id=appointment.id,
                        recorded_by_user_id=user.id, consented=bool(consented))
    session.add(row)
    session.flush()
    log_audit(session, action="scribe.consent_recorded", actor_user_id=user.id,
              entity_type="scribe_consent", entity_id=row.id, details={"consented": bool(consented)})
    return row


def revoke_consent(session: Session, user: User, consent_id: int) -> ScribeConsent:
    row = session.get(ScribeConsent, consent_id)
    doctor = require_approved_doctor(session, user)
    appointment = session.get(Appointment, row.appointment_id) if row else None
    if not row or not appointment or appointment.doctor_id != doctor.id:
        raise PermissionDenied("Consent record not found for your encounter.")
    row.revoked_at = datetime.utcnow()
    for active in session.scalars(select(ClinicalScribeSession).where(
        ClinicalScribeSession.consent_id == row.id, ClinicalScribeSession.state == "recording")):
        active.state, active.stopped_at = "stopped", datetime.utcnow()
    log_audit(session, action="scribe.consent_revoked", actor_user_id=user.id,
              entity_type="scribe_consent", entity_id=row.id)
    session.flush()
    return row


def start_mock_session(session: Session, user: User, appointment_id: int) -> ClinicalScribeSession:
    doctor = require_approved_doctor(session, user)
    appointment = session.get(Appointment, appointment_id)
    if not appointment or appointment.doctor_id != doctor.id or appointment.status != "in_progress":
        raise PermissionDenied("Only the doctor currently conducting this encounter can start the scribe.")
    consent = session.scalar(select(ScribeConsent).where(
        ScribeConsent.appointment_id == appointment.id,
    ).order_by(ScribeConsent.consented_at.desc(), ScribeConsent.id.desc()))
    if not consent or not consent.consented or consent.revoked_at is not None:
        raise PermissionDenied("Recorded patient consent is required before starting.")
    if session.scalar(select(ClinicalScribeSession.id).where(
        ClinicalScribeSession.appointment_id == appointment.id, ClinicalScribeSession.state == "recording")):
        raise ValidationError("A scribe session is already active for this encounter.")
    row = ClinicalScribeSession(patient_id=appointment.patient_id, appointment_id=appointment.id,
                                doctor_id=doctor.id, consent_id=consent.id, state="recording")
    session.add(row)
    session.flush()
    _event(session, row, user, "mock_recording_started")
    return row


def _extract_labeled_fields(transcript: str) -> dict[str, str]:
    # The mock accepts explicit labels only. It does not infer diagnoses or prescribe.
    output = {}
    for label, field in _LABELS.items():
        match = re.search(rf"(?:^|\n)\s*{re.escape(label)}\s*:\s*([^\n]+)", transcript, re.IGNORECASE)
        if match:
            output[field] = match.group(1).strip()
    return output


def stop_mock_session(session: Session, user: User, session_id: int, supplied_transcript: str) -> ClinicalScribeSession:
    doctor = require_approved_doctor(session, user)
    row = session.get(ClinicalScribeSession, session_id)
    if not row or row.doctor_id != doctor.id or row.state != "recording":
        raise PermissionDenied("Active scribe session not found for this doctor.")
    consent = session.get(ScribeConsent, row.consent_id)
    if not consent or consent.revoked_at or not consent.consented:
        row.state, row.stopped_at = "stopped", datetime.utcnow()
        session.flush()
        raise PermissionDenied("Consent was revoked; scribe processing is disabled.")
    transcript = (supplied_transcript or "").strip()
    if not transcript:
        raise ValidationError("Enter the transcript to run the labeled mock extractor.")
    row.transcript = transcript
    row.extracted_items = _extract_labeled_fields(transcript)
    row.state, row.stopped_at = "review_pending", datetime.utcnow()
    _event(session, row, user, "mock_transcript_created")
    log_audit(session, action="scribe.mock_transcript_created", actor_user_id=user.id,
              entity_type="clinical_scribe_session", entity_id=row.id,
              details={"extracted_field_count": len(row.extracted_items)})
    session.flush()
    return row


def approve_mock_items(session: Session, user: User, session_id: int, selected_fields: list[str]) -> ClinicalScribeSession:
    doctor = require_approved_doctor(session, user)
    row = session.get(ClinicalScribeSession, session_id)
    if not row or row.doctor_id != doctor.id or row.state != "review_pending":
        raise PermissionDenied("Only the encounter doctor can review extracted information.")
    extracted = row.extracted_items or {}
    if not selected_fields or any(field not in extracted for field in selected_fields):
        raise ValidationError("Select only extracted fields shown for review.")
    row.approved_items = {field: extracted[field] for field in selected_fields}
    row.reviewed_by_doctor_at = datetime.utcnow()
    row.state = "doctor_reviewed"
    _event(session, row, user, "doctor_approved_fields")
    log_audit(session, action="scribe.fields_approved", actor_user_id=user.id,
              entity_type="clinical_scribe_session", entity_id=row.id,
              details={"approved_fields": selected_fields})
    session.flush()
    return row


def audit_audio_action(session: Session, user: User, session_id: int, action: str) -> None:
    if action not in {"playback", "export"}:
        raise ValidationError("Unknown scribe media action.")
    row = session.get(ClinicalScribeSession, session_id)
    doctor = require_approved_doctor(session, user)
    if not row or row.doctor_id != doctor.id:
        raise PermissionDenied("Scribe session not found for this doctor.")
    # No audio media is stored by the mock adapter; log attempts for future adapter parity.
    _event(session, row, user, f"audio_{action}_unavailable")


def _event(session: Session, row: ClinicalScribeSession, user: User, action: str) -> None:
    session.add(ScribeAuditEvent(session_id=row.id, actor_user_id=user.id, action=action))
    session.flush()
