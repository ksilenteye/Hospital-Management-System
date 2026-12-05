from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from hms.audit import log_audit
from hms.errors import PermissionDenied, ValidationError
from hms.models import (
    MedicationAdministration, NotificationCategory, NurseAssignment, NursingTask,
    PatientObservation, Role, ShiftHandover, User,
)
from hms.services.notifications import send_notification


def _active_assignment(session: Session, nurse_id: int, patient_id: int) -> bool:
    return session.scalar(select(NurseAssignment.id).where(
        NurseAssignment.nurse_user_id == nurse_id,
        NurseAssignment.patient_id == patient_id,
        NurseAssignment.active.is_(True),
    )) is not None


def create_handover(
    session: Session, outgoing: User, *, patient_id: int, incoming_nurse_user_id: int,
    current_care_status: str, outstanding_task_ids: list[int],
    follow_up_observation_ids: list[int], pending_medication_notes: str = "",
    care_updates: str = "", remarks: str = "",
) -> ShiftHandover:
    if outgoing.role != Role.NURSE or outgoing.account_status.value != "active":
        raise PermissionDenied("Active nurse access is required.")
    if not (current_care_status or "").strip():
        raise ValidationError("Enter the patient's current care status.")
    incoming = session.get(User, incoming_nurse_user_id)
    if incoming is None or incoming.role != Role.NURSE or incoming.account_status.value != "active":
        raise ValidationError("Choose an active incoming nurse.")
    if incoming.id == outgoing.id:
        raise ValidationError("Choose a different incoming nurse.")
    if not _active_assignment(session, outgoing.id, patient_id) or not _active_assignment(session, incoming.id, patient_id):
        raise PermissionDenied("Both nurses must be assigned to this patient to create a handover.")
    tasks = list(session.scalars(select(NursingTask).where(
        NursingTask.id.in_(outstanding_task_ids or {-1}), NursingTask.patient_id == patient_id,
        NursingTask.nurse_user_id == outgoing.id, NursingTask.status.notin_(["completed", "cancelled"]),
    )))
    if set(row.id for row in tasks) != set(outstanding_task_ids):
        raise ValidationError("Select only open tasks assigned to you for this patient.")
    observations = list(session.scalars(select(PatientObservation).where(
        PatientObservation.id.in_(follow_up_observation_ids or {-1}),
        PatientObservation.patient_id == patient_id,
    )))
    if set(row.id for row in observations) != set(follow_up_observation_ids):
        raise ValidationError("Select only observations belonging to this patient.")
    row = ShiftHandover(
        patient_id=patient_id, outgoing_nurse_user_id=outgoing.id,
        incoming_nurse_user_id=incoming.id, current_care_status=current_care_status.strip(),
        outstanding_task_ids=sorted(set(outstanding_task_ids)),
        follow_up_observation_ids=sorted(set(follow_up_observation_ids)),
        pending_medication_notes=(pending_medication_notes or "").strip() or None,
        care_updates=(care_updates or "").strip() or None,
        remarks=(remarks or "").strip() or None,
        status="pending",
    )
    session.add(row)
    session.flush()
    log_audit(session, action="nursing.handover_created", actor_user_id=outgoing.id,
              entity_type="shift_handover", entity_id=row.id,
              details={"patient_id": patient_id, "incoming_nurse_user_id": incoming.id})
    send_notification(
        session, recipient_user_id=incoming.id, title="Shift handover awaiting review",
        message=f"A patient shift handover #{row.id} is waiting in your Nurse portal.",
        category=NotificationCategory.HANDOVER, entity_type="shift_handover", entity_id=row.id,
        dedupe_key=f"handover-{row.id}",
    )
    return row


def handovers_for_nurse(session: Session, nurse: User) -> list[ShiftHandover]:
    if nurse.role != Role.NURSE or nurse.account_status.value != "active":
        raise PermissionDenied("Active nurse access is required.")
    return list(session.scalars(select(ShiftHandover).where(
        (ShiftHandover.outgoing_nurse_user_id == nurse.id)
        | (ShiftHandover.incoming_nurse_user_id == nurse.id)
    ).order_by(ShiftHandover.created_at.desc()).limit(100)))


def acknowledge_handover(session: Session, nurse: User, handover_id: int) -> ShiftHandover:
    if nurse.role != Role.NURSE or nurse.account_status.value != "active":
        raise PermissionDenied("Active nurse access is required.")
    row = session.get(ShiftHandover, handover_id)
    if row is None or row.incoming_nurse_user_id != nurse.id:
        raise PermissionDenied("Only the named incoming nurse can acknowledge this handover.")
    if row.status != "pending":
        raise ValidationError("Handover has already been acknowledged.")
    row.status = "acknowledged"
    row.acknowledged_at = datetime.utcnow()
    log_audit(session, action="nursing.handover_acknowledged", actor_user_id=nurse.id,
              entity_type="shift_handover", entity_id=row.id)
    session.flush()
    send_notification(
        session, recipient_user_id=row.outgoing_nurse_user_id, title="Shift handover acknowledged",
        message=f"Handover #{row.id} has been reviewed by the incoming nurse.",
        category=NotificationCategory.HANDOVER, entity_type="shift_handover", entity_id=row.id,
        dedupe_key=f"handover-ack-{row.id}",
    )
    return row
