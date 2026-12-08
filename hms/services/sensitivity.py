from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from hms.audit import log_access, log_audit
from hms.errors import PermissionDenied, ValidationError
from hms.models import (
    ClinicalReport, DiagnosticBooking, DiagnosticResult, Doctor, DoctorPatientAccess, MedicalReport,
    Patient, PatientObservation, Prescription, RestrictedRecordAccess, Role, User,
)
from hms.services.auth import require_patient

LEVELS = {"standard", "restricted", "highly_restricted"}
RECORDS = {
    "medical_report": MedicalReport,
    "clinical_report": ClinicalReport,
    "observation": PatientObservation,
    "prescription": Prescription,
    "diagnostic_result": DiagnosticResult,
}
PURPOSES = {"treatment", "emergency", "follow_up", "other"}
DURATIONS = {"24 hours": timedelta(hours=24), "7 days": timedelta(days=7),
             "30 days": timedelta(days=30), "90 days": timedelta(days=90)}


def _record(session: Session, record_type: str, record_id: int):
    model = RECORDS.get(record_type)
    row = session.get(model, record_id) if model else None
    if not row:
        raise ValidationError("Classified record not found.")
    if record_type == "diagnostic_result":
        booking = session.get(DiagnosticBooking, row.booking_id)
        patient_id = booking.patient_id if booking else None
    else:
        patient_id = getattr(row, "patient_id", None)
    return row, patient_id


def set_sensitivity(session: Session, user: User, record_type: str, record_id: int, level: str) -> None:
    patient = require_patient(session, user)
    if level not in LEVELS:
        raise ValidationError("Choose Standard, Restricted, or Highly Restricted.")
    row, patient_id = _record(session, record_type, record_id)
    if patient_id != patient.id:
        raise PermissionDenied("You can classify only your own record.")
    row.sensitivity = level
    log_audit(session, action="privacy.record_classified", actor_user_id=user.id,
              entity_type=record_type, entity_id=record_id, details={"sensitivity": level})
    session.flush()


def grant_restricted_record_access(session: Session, user: User, doctor_id: int,
                                   record_type: str, record_id: int, purpose: str,
                                   duration: str) -> RestrictedRecordAccess:
    patient = require_patient(session, user)
    row, patient_id = _record(session, record_type, record_id)
    if patient_id != patient.id or row.sensitivity not in {"restricted", "highly_restricted"}:
        raise ValidationError("Choose one of your Restricted or Highly Restricted records.")
    if purpose not in PURPOSES or duration not in DURATIONS:
        raise ValidationError("Choose a valid purpose and time-limited duration.")
    doctor = session.get(Doctor, doctor_id)
    doctor_user = session.get(User, doctor.user_id) if doctor else None
    rel = session.scalar(select(DoctorPatientAccess.id).where(
        DoctorPatientAccess.patient_id == patient.id, DoctorPatientAccess.doctor_id == doctor_id,
        DoctorPatientAccess.active.is_(True)))
    if not doctor or doctor.approval_status.value != "approved" or not doctor_user or doctor_user.account_status.value != "active" or not rel:
        raise PermissionDenied("An active care relationship with an approved doctor is required.")
    access = RestrictedRecordAccess(patient_id=patient.id, doctor_id=doctor_id,
        record_type=record_type, record_id=record_id, purpose=purpose,
        authorized_by_user_id=user.id, expires_at=datetime.utcnow() + DURATIONS[duration])
    session.add(access)
    session.flush()
    log_access(session, actor_user_id=user.id, action="restricted_record.granted",
               patient_id=patient.id, doctor_id=doctor_id,
               details={"record_type": record_type, "record_id": record_id,
                        "purpose": purpose, "expires_at": access.expires_at.isoformat()})
    return access


def has_restricted_access(session: Session, doctor_id: int, patient_id: int,
                          record_type: str, record_id: int, now: datetime | None = None,
                          *, record_audit: bool = False) -> bool:
    now = now or datetime.utcnow()
    relationship = session.scalar(select(DoctorPatientAccess.id).where(
        DoctorPatientAccess.doctor_id == doctor_id,
        DoctorPatientAccess.patient_id == patient_id,
        DoctorPatientAccess.active.is_(True)))
    if not relationship:
        return False
    row = session.scalar(select(RestrictedRecordAccess).where(
        RestrictedRecordAccess.doctor_id == doctor_id,
        RestrictedRecordAccess.patient_id == patient_id,
        RestrictedRecordAccess.record_type == record_type,
        RestrictedRecordAccess.record_id == record_id,
        RestrictedRecordAccess.revoked_at.is_(None),
        RestrictedRecordAccess.expires_at > now,
        # Ordinary clinical record reads are for treatment or follow-up.
        # Emergency access follows its separate, audited grant workflow; an
        # unrelated-purpose token must not silently authorize clinical reads.
        RestrictedRecordAccess.purpose.in_(("treatment", "follow_up")),
    ).order_by(RestrictedRecordAccess.created_at.desc()))
    if row and record_audit:
        log_access(session, actor_user_id=session.get(Doctor, doctor_id).user_id,
                   action="restricted_record.access", patient_id=patient_id,
                   doctor_id=doctor_id,
                   details={"record_type": record_type, "record_id": record_id,
                            "purpose": row.purpose, "authorization_id": row.id})
    return row is not None


def revoke_restricted_access(session: Session, user: User, access_id: int) -> None:
    patient = require_patient(session, user)
    row = session.get(RestrictedRecordAccess, access_id)
    if not row or row.patient_id != patient.id:
        raise PermissionDenied("Restricted-record permission not found.")
    row.revoked_at = datetime.utcnow()
    log_audit(session, action="privacy.restricted_access_revoked", actor_user_id=user.id,
              entity_type="restricted_record_access", entity_id=row.id)
    session.flush()
