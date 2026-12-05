from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from hms.errors import PermissionDenied
from hms.models import AccessHistory, AuditEvent, Patient, Role, User


def log_audit(
    session: Session,
    *,
    action: str,
    actor_user_id: int | None = None,
    entity_type: str | None = None,
    entity_id: int | None = None,
    details: dict | None = None,
) -> None:
    safe = None
    if details:
        safe = {k: v for k, v in details.items() if k not in {"password", "hash", "path", "token"}}
    session.add(
        AuditEvent(
            actor_user_id=actor_user_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            details=safe,
        )
    )


def log_access(
    session: Session,
    *,
    actor_user_id: int,
    action: str,
    patient_id: int | None = None,
    doctor_id: int | None = None,
    report_id: int | None = None,
    details: dict | None = None,
) -> None:
    session.add(
        AccessHistory(
            actor_user_id=actor_user_id,
            action=action,
            patient_id=patient_id,
            doctor_id=doctor_id,
            report_id=report_id,
            details=details,
        )
    )


def query_patient_access_history(session: Session, patient_user: User) -> list[AccessHistory]:
    if patient_user.role != Role.PATIENT or not patient_user.patient:
        raise PermissionDenied("Only patients can access their access history.")
    return list(
        session.scalars(
            select(AccessHistory)
            .where(AccessHistory.patient_id == patient_user.patient.id)
            .order_by(AccessHistory.created_at.desc())
        )
    )


def query_admin_audit_logs(
    session: Session,
    admin_user: User,
    *,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    action_filter: str | None = None,
    actor_id: int | None = None,
) -> list[AuditEvent]:
    if admin_user.role != Role.ADMIN:
        raise PermissionDenied("Only administrators can query full audit logs.")
    query = select(AuditEvent)
    if start_date:
        query = query.where(AuditEvent.created_at >= start_date)
    if end_date:
        query = query.where(AuditEvent.created_at <= end_date)
    if action_filter:
        query = query.where(AuditEvent.action.ilike(f"%{action_filter}%"))
    if actor_id:
        query = query.where(AuditEvent.actor_user_id == actor_id)
    return list(session.scalars(query.order_by(AuditEvent.created_at.desc()).limit(200)))


def query_admin_access_history(
    session: Session,
    admin_user: User,
    *,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    action_filter: str | None = None,
    actor_id: int | None = None,
) -> list[AccessHistory]:
    if admin_user.role != Role.ADMIN:
        raise PermissionDenied("Only administrators can query access history.")
    query = select(AccessHistory)
    if start_date:
        query = query.where(AccessHistory.created_at >= start_date)
    if end_date:
        query = query.where(AccessHistory.created_at <= end_date)
    if action_filter:
        query = query.where(AccessHistory.action.ilike(f"%{action_filter}%"))
    if actor_id:
        query = query.where(AccessHistory.actor_user_id == actor_id)
    return list(session.scalars(query.order_by(AccessHistory.created_at.desc()).limit(200)))

