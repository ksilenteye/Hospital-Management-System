from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from hms.audit import log_audit
from hms.errors import PermissionDenied, ValidationError
from hms.models import (
    AccountStatus, MedicationAdministration, NotificationCategory, NurseAssignment,
    Doctor, Prescription, PrescriptionVersion, Role, User,
)
from hms.services.notifications import send_notification


ADMINISTRATION_STATUSES = {"administered", "refused", "missed", "delayed", "withheld"}


def _nurse_assigned(session: Session, nurse: User, patient_id: int) -> None:
    if nurse.role != Role.NURSE or nurse.account_status != AccountStatus.ACTIVE:
        raise PermissionDenied("Active nurse access is required.")
    assignment = session.scalar(select(NurseAssignment).where(
        NurseAssignment.nurse_user_id == nurse.id,
        NurseAssignment.patient_id == patient_id,
        NurseAssignment.active.is_(True),
    ))
    if assignment is None:
        raise PermissionDenied("Medication access is restricted to patients assigned to your shift.")


def list_prescriptions_for_assigned_patients(session: Session, nurse: User) -> list[tuple[Prescription, PrescriptionVersion]]:
    if nurse.role != Role.NURSE or nurse.account_status != AccountStatus.ACTIVE:
        raise PermissionDenied("Active nurse access is required.")
    patient_ids = list(session.scalars(select(NurseAssignment.patient_id).where(
        NurseAssignment.nurse_user_id == nurse.id, NurseAssignment.active.is_(True)
    )))
    if not patient_ids:
        return []
    prescriptions = list(session.scalars(select(Prescription).where(
        Prescription.patient_id.in_(patient_ids), Prescription.status == "finalized"
    ).order_by(Prescription.finalized_at.desc())))
    superseded_ids = set(session.scalars(select(Prescription.amendment_of_id).where(
        Prescription.patient_id.in_(patient_ids), Prescription.status == "finalized",
        Prescription.amendment_of_id.is_not(None),
    )))
    result = []
    for prescription in prescriptions:
        if prescription.id in superseded_ids:
            continue
        version = session.scalar(select(PrescriptionVersion).where(
            PrescriptionVersion.prescription_id == prescription.id,
            PrescriptionVersion.state == "finalized",
        ).order_by(PrescriptionVersion.version_number.desc()))
        if version:
            result.append((prescription, version))
    return result


def record_administration(
    session: Session, nurse: User, *, prescription_id: int,
    prescription_version_id: int, item_index: int, status: str,
    actual_dose: str | None, actual_route: str | None, event_at: datetime,
    patient_response: str | None = None, reason: str | None = None,
) -> MedicationAdministration:
    prescription = session.get(Prescription, prescription_id)
    if prescription is None or prescription.status != "finalized":
        raise ValidationError("Choose an active finalized prescription.")
    _nurse_assigned(session, nurse, prescription.patient_id)
    version = session.get(PrescriptionVersion, prescription_version_id)
    if version is None or version.prescription_id != prescription.id or version.state != "finalized":
        raise ValidationError("Choose an item from a finalized prescription version.")
    if item_index < 0 or item_index >= len(version.items):
        raise ValidationError("Choose a valid prescription item.")
    if status not in ADMINISTRATION_STATUSES:
        raise ValidationError("Choose a valid administration outcome.")
    if event_at.utcoffset() is not None:
        raise ValidationError("Administration time must use the app's local naive datetime format.")
    if status == "administered":
        if not (actual_dose or "").strip() or not (actual_route or "").strip():
            raise ValidationError("Record the actual dose and route for an administered medicine.")
    elif not (reason or "").strip():
        raise ValidationError("Enter a reason for a refused, missed, delayed, or withheld medicine.")
    event = MedicationAdministration(
        patient_id=prescription.patient_id, prescription_id=prescription.id,
        prescription_version_id=version.id, prescription_item_index=item_index,
        nurse_user_id=nurse.id, status=status,
        actual_dose=(actual_dose or "").strip() or None,
        actual_route=(actual_route or "").strip() or None,
        event_at=event_at, patient_response=(patient_response or "").strip() or None,
        reason=(reason or "").strip() or None,
    )
    session.add(event)
    session.flush()
    log_audit(session, action=f"medication.{status}", actor_user_id=nurse.id,
              entity_type="medication_administration", entity_id=event.id,
              details={"patient_id": prescription.patient_id, "prescription_id": prescription.id})
    doctor = session.get(Doctor, prescription.doctor_id)
    if doctor:
        send_notification(
            session, recipient_user_id=doctor.user_id, title="Medication administration recorded",
            message=f"A nurse recorded a medication event ({status}) for prescription #{prescription.id}.",
            category=NotificationCategory.MEDICATION, entity_type="medication_administration", entity_id=event.id,
        )
    return event


def administrations_for_nurse(session: Session, nurse: User) -> list[MedicationAdministration]:
    if nurse.role != Role.NURSE or nurse.account_status != AccountStatus.ACTIVE:
        raise PermissionDenied("Active nurse access is required.")
    return list(session.scalars(select(MedicationAdministration).where(
        MedicationAdministration.nurse_user_id == nurse.id
    ).order_by(MedicationAdministration.event_at.desc()).limit(100)))
