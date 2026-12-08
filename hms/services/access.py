from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from hms.audit import log_access, log_audit
from hms.errors import PermissionDenied, ValidationError
from hms.models import (
    AccountStatus,
    AccessDirection,
    AccessRequest,
    Doctor,
    DoctorPatientAccess,
    ClinicalEntry,
    ClinicalEntryAccessGrant,
    EmergencyAccessGrant,
    EmergencyAccessRequest,
    EmergencyDisclosure,
    EmergencyPostReview,
    DiagnosticResultAccessGrant,
    GrantType,
    MedicalReport,
    ObservationAccessGrant,
    ApprovalStatus,
    Patient,
    PatientLegalProxy,
    PatientObservation,
    PatientTransfer,
    PatientTransferItem,
    ProxyRelationship,
    ProxyScope,
    ReportAccessGrant,
    RequestStatus,
    Role,
    TransferStatus,
    Urgency,
    User,
)
from hms.services.auth import require_admin, require_approved_doctor, require_patient, require_user


PERMISSION_DURATIONS = {
    "24 hours": timedelta(hours=24),
    "7 days": timedelta(days=7),
    "30 days": timedelta(days=30),
    "90 days": timedelta(days=90),
    "Until revoked": None,
}


@dataclass(frozen=True)
class PatientIdentifier:
    """Minimal directory identifier; deliberately excludes demographic fields."""
    id: int
    patient_code: str


def _now(value: datetime | None = None) -> datetime:
    """Naive UTC timestamps are used consistently by the existing SQLite schema."""
    value = value or datetime.utcnow()
    if value.utcoffset() is not None:
        raise ValidationError("Permission timestamps must be naive UTC values.")
    return value


def _expiry_for(duration: str, now: datetime) -> datetime | None:
    if duration not in PERMISSION_DURATIONS:
        raise ValidationError("Choose a supported permission duration.")
    delta = PERMISSION_DURATIONS[duration]
    return now + delta if delta is not None else None


def _expire_grant(session: Session, grant, now: datetime, *, kind: str) -> bool:
    if not grant.active or grant.expires_at is None or grant.expires_at > now:
        return False
    grant.active = False
    log_audit(
        session, action="permission.expired",
        actor_user_id=None,
        entity_type=kind, entity_id=grant.id,
        details={"patient_id": grant.patient_id, "doctor_id": grant.doctor_id},
    )
    return True


def active_relationship(session: Session, doctor_id: int, patient_id: int) -> DoctorPatientAccess | None:
    return session.scalar(
        select(DoctorPatientAccess).where(
            DoctorPatientAccess.doctor_id == doctor_id,
            DoctorPatientAccess.patient_id == patient_id,
            DoctorPatientAccess.active.is_(True),
        )
    )


def request_relationship(
    session: Session,
    user: User,
    *,
    patient_id: int | None = None,
    doctor_id: int | None = None,
    message: str | None = None,
) -> AccessRequest:
    actor = require_user(session, user.id)
    if actor.role == Role.PATIENT:
        patient = require_patient(session, actor)
        if doctor_id is None:
            raise ValidationError("Doctor is required.")
        doctor = session.get(Doctor, doctor_id)
        if doctor is None:
            raise ValidationError("Doctor not found.")
        direction = AccessDirection.PATIENT_TO_DOCTOR
        pid, did = patient.id, doctor.id
    elif actor.role == Role.DOCTOR:
        doctor = require_approved_doctor(session, actor)
        if patient_id is None:
            raise ValidationError("Patient is required.")
        patient = session.get(Patient, patient_id)
        if patient is None:
            raise ValidationError("Patient not found.")
        direction = AccessDirection.DOCTOR_TO_PATIENT
        pid, did = patient.id, doctor.id
    else:
        raise PermissionDenied("Administrators cannot create clinical relationships.")
    if active_relationship(session, did, pid):
        raise ValidationError("A relationship already exists.")
    pending = session.scalar(
        select(AccessRequest).where(
            AccessRequest.patient_id == pid,
            AccessRequest.doctor_id == did,
            AccessRequest.status == RequestStatus.PENDING,
        )
    )
    if pending:
        raise ValidationError("A pending request already exists.")
    req = AccessRequest(
        patient_id=pid,
        doctor_id=did,
        direction=direction,
        status=RequestStatus.PENDING,
        message=message,
    )
    session.add(req)
    session.flush()
    log_access(session, actor_user_id=actor.id, action="access.request", patient_id=pid, doctor_id=did)
    log_audit(session, action="relationship.requested", actor_user_id=actor.id,
              entity_type="access_request", entity_id=req.id,
              details={"patient_id": pid, "doctor_id": did})
    return req


def resolve_relationship(session: Session, user: User, request_id: int, accept: bool) -> AccessRequest:
    actor = require_user(session, user.id)
    req = session.get(AccessRequest, request_id)
    if req is None or req.status != RequestStatus.PENDING:
        raise ValidationError("Request is not pending.")
    if req.direction == AccessDirection.PATIENT_TO_DOCTOR:
        doctor = require_approved_doctor(session, actor)
        if doctor.id != req.doctor_id:
            raise PermissionDenied("Only the requested doctor can respond.")
    else:
        patient = require_patient(session, actor)
        if patient.id != req.patient_id:
            raise PermissionDenied("Only the requested patient can respond.")
    req.resolved_at = datetime.utcnow()
    if accept:
        req.status = RequestStatus.ACCEPTED
        rel = DoctorPatientAccess(doctor_id=req.doctor_id, patient_id=req.patient_id, active=True)
        session.add(rel)
        log_access(session, actor_user_id=actor.id, action="access.accepted", patient_id=req.patient_id, doctor_id=req.doctor_id)
    else:
        req.status = RequestStatus.REJECTED
        log_access(session, actor_user_id=actor.id, action="access.rejected", patient_id=req.patient_id, doctor_id=req.doctor_id)
    session.flush()
    log_audit(session, action="relationship.accepted" if accept else "relationship.rejected",
              actor_user_id=actor.id, entity_type="access_request", entity_id=req.id,
              details={"patient_id": req.patient_id, "doctor_id": req.doctor_id})
    return req


def revoke_relationship(session: Session, user: User, doctor_id: int, patient_id: int) -> None:
    actor = require_user(session, user.id)
    rel = active_relationship(session, doctor_id, patient_id)
    if rel is None:
        raise ValidationError("No active relationship.")
    if actor.role == Role.PATIENT:
        patient = require_patient(session, actor)
        if patient.id != patient_id:
            raise PermissionDenied("Cannot revoke another patient's relationship.")
    elif actor.role == Role.DOCTOR:
        doctor = require_approved_doctor(session, actor)
        if doctor.id != doctor_id:
            raise PermissionDenied("Cannot revoke another doctor's relationship.")
    else:
        require_admin(actor)
    rel.active = False
    rel.revoked_at = datetime.utcnow()
    for grant in session.scalars(
        select(ReportAccessGrant).where(
            ReportAccessGrant.doctor_id == doctor_id,
            ReportAccessGrant.patient_id == patient_id,
            ReportAccessGrant.active.is_(True),
            ReportAccessGrant.source != "transfer",
        )
    ):
        grant.active = False
        grant.revoked_at = datetime.utcnow()
        log_audit(session, action="permission.relationship_revoked", actor_user_id=actor.id,
                  entity_type="report_access_grant", entity_id=grant.id,
                  details={"patient_id": patient_id, "doctor_id": doctor_id})
    for grant_model in (ObservationAccessGrant, ClinicalEntryAccessGrant):
        for grant in session.scalars(select(grant_model).where(
            grant_model.doctor_id == doctor_id,
            grant_model.patient_id == patient_id,
            grant_model.active.is_(True),
        )):
            grant.active = False
            grant.revoked_at = datetime.utcnow()
            log_audit(session, action="permission.relationship_revoked", actor_user_id=actor.id,
                      entity_type=grant_model.__tablename__, entity_id=grant.id,
                      details={"patient_id": patient_id, "doctor_id": doctor_id})
    for grant in session.scalars(select(DiagnosticResultAccessGrant).where(
        DiagnosticResultAccessGrant.doctor_id == doctor_id,
        DiagnosticResultAccessGrant.patient_id == patient_id,
        DiagnosticResultAccessGrant.revoked_at.is_(None),
    )):
        grant.revoked_at = datetime.utcnow()
        log_audit(session, action="permission.relationship_revoked", actor_user_id=actor.id,
                  entity_type="diagnostic_result_access_grant", entity_id=grant.id,
                  details={"patient_id": patient_id, "doctor_id": doctor_id})
    from hms.models import RestrictedRecordAccess
    for grant in session.scalars(select(RestrictedRecordAccess).where(
        RestrictedRecordAccess.doctor_id == doctor_id,
        RestrictedRecordAccess.patient_id == patient_id,
        RestrictedRecordAccess.revoked_at.is_(None))):
        grant.revoked_at = datetime.utcnow()
    log_access(session, actor_user_id=actor.id, action="access.revoked", patient_id=patient_id, doctor_id=doctor_id)
    session.flush()
    log_audit(session, action="relationship.terminated", actor_user_id=actor.id,
              entity_type="doctor_patient_access", entity_id=rel.id,
              details={"patient_id": patient_id, "doctor_id": doctor_id})


def set_transfer_authorization(session: Session, user: User, doctor_id: int, allowed: bool) -> DoctorPatientAccess:
    patient = require_patient(session, user)
    rel = active_relationship(session, doctor_id, patient.id)
    if rel is None:
        raise ValidationError("No active relationship with this doctor.")
    rel.allow_transfers = allowed
    session.flush()
    return rel


def search_patients(session: Session, user: User, query: str) -> list[PatientIdentifier]:
    require_approved_doctor(session, user)
    q = (query or "").strip()
    if not q:
        raise ValidationError("Enter a patient code.")
    patient = session.scalar(select(Patient).where(Patient.patient_code == q.upper()).limit(1))
    return [PatientIdentifier(id=patient.id, patient_code=patient.patient_code)] if patient else []


def list_relationship_identifiers(session: Session, user: User) -> list[PatientIdentifier]:
    doctor = require_approved_doctor(session, user)
    relationships = session.scalars(select(DoctorPatientAccess).where(
        DoctorPatientAccess.doctor_id == doctor.id,
        DoctorPatientAccess.active.is_(True),
    ))
    identifiers: list[PatientIdentifier] = []
    for relation in relationships:
        patient = session.get(Patient, relation.patient_id)
        if patient is not None:
            identifiers.append(PatientIdentifier(id=patient.id, patient_code=patient.patient_code))
    return identifiers


def grant_report_access(
    session: Session,
    user: User,
    *,
    doctor_id: int,
    report_id: int | None = None,
    category: str | None = None,
    source: str = "patient",
    duration: str,
    now: datetime | None = None,
) -> ReportAccessGrant:
    now = _now(now)
    actor = require_user(session, user.id)
    if actor.role != Role.PATIENT or source not in {"patient", "upload_share_explicit"}:
        raise PermissionDenied("Only the patient can grant report access.")
    target = session.get(Doctor, doctor_id)
    target_user = session.get(User, target.user_id) if target else None
    if (target is None or target.approval_status != ApprovalStatus.APPROVED or target_user is None
            or target_user.account_status != AccountStatus.ACTIVE):
        raise ValidationError("Access can only be granted to an active, approved doctor.")
    if report_id:
        report = session.get(MedicalReport, report_id)
        if report is None:
            raise ValidationError("Report not found.")
        patient_id = report.patient_id
        grant_type = GrantType.REPORT
    elif category:
        if actor.role != Role.PATIENT:
            raise PermissionDenied("Only the patient can create category grants.")
        patient = require_patient(session, actor)
        patient_id = patient.id
        grant_type = GrantType.CATEGORY
    else:
        raise ValidationError("A report or category is required.")
    patient = require_patient(session, actor)
    if patient.id != patient_id:
        raise PermissionDenied("Cannot share another patient's reports.")
    expires_at = _expiry_for(duration, now)
    grant = ReportAccessGrant(
        patient_id=patient_id,
        doctor_id=doctor_id,
        grant_type=grant_type,
        report_id=report_id,
        category=category,
        applies_to_uploaded_before=now if grant_type == GrantType.CATEGORY else None,
        active=True,
        expires_at=expires_at,
        source=source,
    )
    session.add(grant)
    session.flush()
    log_access(
        session,
        actor_user_id=actor.id,
        action="grant.create",
        patient_id=patient_id,
        doctor_id=doctor_id,
        report_id=report_id,
        details={"type": grant_type.value, "category": category, "expires_at": expires_at.isoformat() if expires_at else None},
    )
    log_audit(session, action="permission.report_granted", actor_user_id=actor.id,
              entity_type="report_access_grant", entity_id=grant.id,
              details={"patient_id": patient_id, "doctor_id": doctor_id, "duration": duration})
    return grant


def revoke_grant(session: Session, user: User, grant_id: int) -> None:
    patient = require_patient(session, user)
    grant = session.get(ReportAccessGrant, grant_id)
    if grant is None or grant.patient_id != patient.id:
        raise PermissionDenied("Grant not found.")
    grant.active = False
    grant.revoked_at = datetime.utcnow()
    log_access(session, actor_user_id=user.id, action="grant.revoke", patient_id=patient.id, doctor_id=grant.doctor_id, report_id=grant.report_id)
    session.flush()
    log_audit(session, action="permission.report_revoked", actor_user_id=user.id,
              entity_type="report_access_grant", entity_id=grant.id,
              details={"patient_id": patient.id, "doctor_id": grant.doctor_id})


def _patient_grant_context(session: Session, user: User, doctor_id: int):
    actor = require_user(session, user.id)
    patient = require_patient(session, actor)
    doctor = session.get(Doctor, doctor_id)
    target_user = session.get(User, doctor.user_id) if doctor else None
    if (doctor is None or doctor.approval_status != ApprovalStatus.APPROVED or target_user is None
            or target_user.account_status != AccountStatus.ACTIVE):
        raise ValidationError("Access can only be granted to an active, approved doctor.")
    relationship = active_relationship(session, doctor_id, patient.id)
    if relationship is None:
        raise ValidationError("An active care relationship is required to grant record access.")
    return actor, patient, relationship


def grant_observation_access(
    session: Session, user: User, *, doctor_id: int, observation_id: int,
    duration: str, now: datetime | None = None,
) -> ObservationAccessGrant:
    now = _now(now)
    actor, patient, relationship = _patient_grant_context(session, user, doctor_id)
    observation = session.get(PatientObservation, observation_id)
    if observation is None or observation.patient_id != patient.id:
        raise ValidationError("Observation not found.")
    grant = ObservationAccessGrant(
        patient_id=patient.id, doctor_id=doctor_id, observation_id=observation.id,
        relationship_id=relationship.id, granted_by_user_id=actor.id,
        active=True, created_at=now, expires_at=_expiry_for(duration, now),
    )
    session.add(grant)
    session.flush()
    log_access(session, actor_user_id=actor.id, action="grant.observation.create",
               patient_id=patient.id, doctor_id=doctor_id,
               details={"grant_id": grant.id, "observation_id": observation.id, "duration": duration})
    log_audit(session, action="permission.observation_granted", actor_user_id=actor.id,
              entity_type="observation_access_grant", entity_id=grant.id,
              details={"patient_id": patient.id, "doctor_id": doctor_id,
                       "observation_id": observation.id, "duration": duration})
    return grant


def grant_clinical_entry_access(
    session: Session, user: User, *, doctor_id: int, entry_id: int,
    duration: str, now: datetime | None = None,
) -> ClinicalEntryAccessGrant:
    now = _now(now)
    actor, patient, relationship = _patient_grant_context(session, user, doctor_id)
    entry = session.get(ClinicalEntry, entry_id)
    if entry is None or entry.patient_id != patient.id or entry.superseded_by_id is not None:
        raise ValidationError("History entry not found.")
    grant = ClinicalEntryAccessGrant(
        patient_id=patient.id, doctor_id=doctor_id, entry_id=entry.id,
        relationship_id=relationship.id, granted_by_user_id=actor.id,
        active=True, created_at=now, expires_at=_expiry_for(duration, now),
    )
    session.add(grant)
    session.flush()
    log_access(session, actor_user_id=actor.id, action="grant.history.create",
               patient_id=patient.id, doctor_id=doctor_id,
               details={"grant_id": grant.id, "entry_id": entry.id, "duration": duration})
    log_audit(session, action="permission.history_granted", actor_user_id=actor.id,
              entity_type="clinical_entry_access_grant", entity_id=grant.id,
              details={"patient_id": patient.id, "doctor_id": doctor_id,
                       "entry_id": entry.id, "duration": duration})
    return grant


def revoke_record_grant(session: Session, user: User, *, grant_kind: str, grant_id: int) -> None:
    patient = require_patient(session, user)
    models = {
        "observation": (ObservationAccessGrant, "permission.observation_revoked"),
        "history": (ClinicalEntryAccessGrant, "permission.history_revoked"),
    }
    if grant_kind not in models:
        raise ValidationError("Unknown record permission type.")
    model, action = models[grant_kind]
    grant = session.get(model, grant_id)
    if grant is None or grant.patient_id != patient.id:
        raise PermissionDenied("Grant not found.")
    if grant.active:
        grant.active = False
        grant.revoked_at = datetime.utcnow()
    log_access(session, actor_user_id=user.id, action=f"grant.{grant_kind}.revoke",
               patient_id=patient.id, doctor_id=grant.doctor_id,
               details={"grant_id": grant.id})
    session.flush()
    log_audit(session, action=action, actor_user_id=user.id,
              entity_type=model.__tablename__, entity_id=grant.id,
              details={"patient_id": patient.id, "doctor_id": grant.doctor_id})


def _active_emergency_grant(session: Session, doctor_id: int, patient_id: int, now: datetime) -> EmergencyAccessGrant | None:
    return session.scalar(
        select(EmergencyAccessGrant).where(
            EmergencyAccessGrant.doctor_id == doctor_id,
            EmergencyAccessGrant.patient_id == patient_id,
            EmergencyAccessGrant.revoked_at.is_(None),
            EmergencyAccessGrant.expires_at > now,
        )
    )


def _validate_emergency_scope(session: Session, patient_id: int, scope: dict) -> dict:
    """Normalize the deliberately small emergency scope contract."""
    if not isinstance(scope, dict) or not scope or set(scope) - {
        "profile", "all_reports", "report_ids", "all_observations", "observation_ids"
    }:
        raise ValidationError("Emergency scope must contain supported, explicit permissions.")
    for flag in ("profile", "all_reports", "all_observations"):
        if flag in scope and type(scope[flag]) is not bool:
            raise ValidationError(f"Emergency scope {flag} must be true or false.")
    normalized = {"profile": scope.get("profile", False),
                  "all_reports": scope.get("all_reports", False),
                  "all_observations": scope.get("all_observations", False)}
    for key, model in (("report_ids", MedicalReport), ("observation_ids", PatientObservation)):
        values = scope.get(key, [])
        if not isinstance(values, list) or any(type(value) is not int or value <= 0 for value in values):
            raise ValidationError(f"Emergency scope {key} must be a list of positive IDs.")
        values = list(dict.fromkeys(values))
        for value in values:
            row = session.get(model, value)
            if row is None or row.patient_id != patient_id:
                raise ValidationError(f"Emergency scope contains an item outside this patient.")
        normalized[key] = values
    if not (normalized["profile"] or normalized["all_reports"] or normalized["report_ids"]
            or normalized["all_observations"] or normalized["observation_ids"]):
        raise ValidationError("Emergency scope must grant at least one explicit permission.")
    return normalized


def _scope_is_subset(approved: dict, requested: dict) -> bool:
    if approved["profile"] and not requested["profile"]:
        return False
    if approved["all_reports"] and not requested["all_reports"]:
        return False
    if approved["all_observations"] and not requested["all_observations"]:
        return False
    reports_ok = requested["all_reports"] or set(approved["report_ids"]).issubset(requested["report_ids"])
    observations_ok = requested["all_observations"] or set(approved["observation_ids"]).issubset(requested["observation_ids"])
    return reports_ok and observations_ok


def _doctor_for(session: Session, user: User) -> Doctor | None:
    if user.role != Role.DOCTOR:
        return None
    doctor = session.scalar(select(Doctor).where(Doctor.user_id == user.id))
    if doctor is None or user.account_status.value != "active" or doctor.approval_status.value != "approved":
        return None
    return doctor


def can_view_patient_profile(session: Session, user: User, patient_id: int, *, now: datetime | None = None) -> bool:
    user = session.get(User, user.id)
    if user is None:
        return False
    now = _now(now)
    patient = session.get(Patient, patient_id)
    if patient is None:
        return False
    if user.role == Role.PATIENT:
        return patient.user_id == user.id
    if user.role == Role.ADMIN:
        return False
    doctor = _doctor_for(session, user)
    if doctor is None:
        return False
    grant = _active_emergency_grant(session, doctor.id, patient_id, now)
    if grant:
        try:
            scope = _validate_emergency_scope(session, patient_id, grant.approved_scope)
        except ValidationError:
            return False
        return scope["profile"]
    return False


def can_view_relationship_identifier(session: Session, user: User, patient_id: int) -> bool:
    """Authorize the patient code needed to manage a care relationship, not profile data."""
    actor = session.get(User, user.id)
    patient = session.get(Patient, patient_id)
    if actor is None or patient is None:
        return False
    if actor.role == Role.PATIENT:
        return patient.user_id == actor.id
    doctor = _doctor_for(session, actor)
    return bool(doctor and active_relationship(session, doctor.id, patient_id))


def _report_via_grant(session: Session, doctor_id: int, report: MedicalReport, now: datetime) -> bool:
    grants = list(
        session.scalars(
            select(ReportAccessGrant).where(
                ReportAccessGrant.doctor_id == doctor_id,
                ReportAccessGrant.patient_id == report.patient_id,
                ReportAccessGrant.active.is_(True),
            )
        )
    )
    expired_ids = {g.id for g in grants if _expire_grant(session, g, now, kind="report_access_grant")}
    for g in grants:
        if g.id in expired_ids:
            continue
        if g.source in {"uploader", "upload_share"}:
            continue
        if g.grant_type == GrantType.REPORT and g.report_id == report.id:
            return True
        if g.grant_type == GrantType.TRANSFER and g.report_id == report.id:
            return True
        if g.grant_type == GrantType.CATEGORY and g.category == report.report_type:
            if g.applies_to_uploaded_before and report.uploaded_at <= g.applies_to_uploaded_before:
                return True
    return False


def can_view_report(session: Session, user: User, report: MedicalReport, *, now: datetime | None = None) -> bool:
    user = session.get(User, user.id)
    if user is None:
        return False
    now = _now(now)
    if user.role == Role.PATIENT:
        patient = session.get(Patient, report.patient_id)
        return bool(patient and patient.user_id == user.id)
    if user.role == Role.ADMIN:
        return False
    doctor = _doctor_for(session, user)
    if doctor is None:
        return False
    if report.sensitivity in {"restricted", "highly_restricted"}:
        from hms.services.sensitivity import has_restricted_access
        if not has_restricted_access(session, doctor.id, report.patient_id,
                                     "medical_report", report.id, now=now):
            return False
    if _report_via_grant(session, doctor.id, report, now):
        return True
    grant = _active_emergency_grant(session, doctor.id, report.patient_id, now)
    if grant:
        try:
            scope = _validate_emergency_scope(session, report.patient_id, grant.approved_scope)
        except ValidationError:
            return False
        if scope["all_reports"]:
            return True
        return report.id in scope["report_ids"]
    return False


def can_view_observation(session: Session, user: User, obs: PatientObservation, *, now: datetime | None = None) -> bool:
    user = session.get(User, user.id)
    if user is None:
        return False
    now = _now(now)
    if user.role == Role.PATIENT:
        patient = session.get(Patient, obs.patient_id)
        return bool(patient and patient.user_id == user.id)
    if obs.source_report_id:
        report = session.get(MedicalReport, obs.source_report_id)
        if report is None or report.patient_id != obs.patient_id:
            return False
        if can_view_report(session, user, report, now=now):
            return True
    doctor = _doctor_for(session, user)
    if doctor is None:
        return False
    if obs.sensitivity in {"restricted", "highly_restricted"}:
        from hms.services.sensitivity import has_restricted_access
        if not has_restricted_access(session, doctor.id, obs.patient_id,
                                     "observation", obs.id, now=now):
            return False
    grants = session.scalars(select(ObservationAccessGrant).where(
        ObservationAccessGrant.observation_id == obs.id,
        ObservationAccessGrant.patient_id == obs.patient_id,
        ObservationAccessGrant.doctor_id == doctor.id,
        ObservationAccessGrant.active.is_(True),
    ))
    permissions = list(grants)
    expired_ids = {g.id for g in permissions if _expire_grant(session, g, now, kind="observation_access_grant")}
    if any(g.id not in expired_ids for g in permissions):
        return True
    emergency_grant = _active_emergency_grant(session, doctor.id, obs.patient_id, now)
    if emergency_grant:
        try:
            scope = _validate_emergency_scope(session, obs.patient_id, emergency_grant.approved_scope)
            if scope["all_observations"] or obs.id in scope["observation_ids"]:
                return True
        except ValidationError:
            pass
    return bool(session.scalar(
        select(PatientTransferItem.id)
        .join(PatientTransfer, PatientTransfer.id == PatientTransferItem.transfer_id)
        .where(
            PatientTransfer.patient_id == obs.patient_id,
            PatientTransfer.receiving_doctor_id == doctor.id,
            PatientTransfer.status == TransferStatus.COMPLETED,
            PatientTransferItem.item_type == "observation",
            PatientTransferItem.item_id == obs.id,
        )
    ))


def can_view_clinical_entry(
    session: Session, user: User, entry: ClinicalEntry, *, now: datetime | None = None,
) -> bool:
    user = session.get(User, user.id)
    if user is None or entry.superseded_by_id is not None:
        return False
    if user.role == Role.PATIENT:
        patient = session.get(Patient, entry.patient_id)
        return bool(patient and patient.user_id == user.id)
    doctor = _doctor_for(session, user)
    if doctor is None:
        return False
    now = _now(now)
    grants = list(session.scalars(select(ClinicalEntryAccessGrant).where(
        ClinicalEntryAccessGrant.entry_id == entry.id,
        ClinicalEntryAccessGrant.patient_id == entry.patient_id,
        ClinicalEntryAccessGrant.doctor_id == doctor.id,
        ClinicalEntryAccessGrant.active.is_(True),
    )))
    expired_ids = {g.id for g in grants if _expire_grant(session, g, now, kind="clinical_entry_access_grant")}
    return any(g.id not in expired_ids for g in grants)


def assert_can_view_report(session: Session, user: User, report: MedicalReport) -> None:
    if not can_view_report(session, user, report):
        raise PermissionDenied("Not authorized to view this report.")


def request_emergency_access(
    session: Session,
    user: User,
    *,
    patient_id: int,
    reason: str,
    urgency: Urgency,
    clinical_context: str | None,
    requested_scope: dict,
) -> EmergencyAccessRequest:
    doctor = require_approved_doctor(session, user)
    if session.get(Patient, patient_id) is None:
        raise ValidationError("Patient not found.")
    if not (reason or "").strip():
        raise ValidationError("A clinical reason is required.")
    requested_scope = _validate_emergency_scope(session, patient_id, requested_scope)
    req = EmergencyAccessRequest(
        doctor_id=doctor.id,
        patient_id=patient_id,
        reason=reason.strip(),
        urgency=urgency,
        clinical_context=clinical_context,
        requested_scope=requested_scope,
        status=RequestStatus.PENDING,
    )
    session.add(req)
    session.flush()
    log_audit(session, action="emergency.request", actor_user_id=user.id, entity_type="emergency_request", entity_id=req.id)
    return req


def review_emergency_request(
    session: Session,
    admin: User,
    request_id: int,
    *,
    approve: bool,
    hours: int = 6,
    approved_scope: dict | None = None,
    reason: str | None = None,
) -> EmergencyAccessRequest:
    require_admin(admin)
    if type(hours) is not int or not 1 <= hours <= 24:
        raise ValidationError("Emergency grants must expire within 1 to 24 hours.")
    req = session.get(EmergencyAccessRequest, request_id)
    if req is None or req.status != RequestStatus.PENDING:
        raise ValidationError("Emergency request is not pending.")
    if approve:
        requested = _validate_emergency_scope(session, req.patient_id, req.requested_scope)
        approved = _validate_emergency_scope(session, req.patient_id, approved_scope if approved_scope is not None else requested)
        if not _scope_is_subset(approved, requested):
            raise PermissionDenied("Approved emergency scope cannot exceed the requested scope.")
        req.status = RequestStatus.ACCEPTED
        grant = EmergencyAccessGrant(
            request_id=req.id,
            doctor_id=req.doctor_id,
            patient_id=req.patient_id,
            approved_by=admin.id,
            approved_scope=approved,
            expires_at=datetime.utcnow() + timedelta(hours=hours),
            decision_reason=reason,
        )
        session.add(grant)
    else:
        req.status = RequestStatus.REJECTED
    log_audit(
        session,
        action="emergency.decision",
        actor_user_id=admin.id,
        entity_type="emergency_request",
        entity_id=req.id,
        details={"approved": approve},
    )
    session.flush()
    return req


def record_emergency_disclosure(session: Session, user: User, grant: EmergencyAccessGrant, entity_type: str, entity_id: int) -> None:
    actor = require_user(session, user.id)
    if grant.revoked_at or grant.expires_at <= datetime.utcnow():
        raise PermissionDenied("Emergency grant is not active.")
    doctor = session.get(Doctor, grant.doctor_id)
    if actor.role == Role.ADMIN:
        require_admin(actor)
    elif actor.role == Role.DOCTOR:
        require_approved_doctor(session, actor)
    if actor.role != Role.ADMIN and (doctor is None or doctor.user_id != actor.id):
        raise PermissionDenied("Only the requesting doctor or an administrator can record disclosure.")
    scope = _validate_emergency_scope(session, grant.patient_id, grant.approved_scope)
    if entity_type == "report":
        row = session.get(MedicalReport, entity_id)
        allowed = bool(row and row.patient_id == grant.patient_id and (scope["all_reports"] or entity_id in scope["report_ids"]))
    elif entity_type == "observation":
        row = session.get(PatientObservation, entity_id)
        allowed = bool(row and row.patient_id == grant.patient_id
                       and (scope["all_observations"] or entity_id in scope["observation_ids"]))
    elif entity_type == "profile":
        allowed = scope["profile"]
    else:
        allowed = False
    if not allowed:
        raise PermissionDenied("Disclosure is outside the approved emergency scope.")
    session.add(
        EmergencyDisclosure(
            grant_id=grant.id,
            actor_user_id=user.id,
            entity_type=entity_type,
            entity_id=entity_id,
        )
    )
    session.flush()
    log_audit(session, action="emergency.disclosure", actor_user_id=actor.id,
              entity_type=entity_type, entity_id=entity_id, details={"grant_id": grant.id})


def disclose_emergency_report(session: Session, admin: User, grant_id: int, report_id: int) -> MedicalReport:
    require_admin(admin)
    grant = session.get(EmergencyAccessGrant, grant_id)
    report = session.get(MedicalReport, report_id)
    if grant is None or report is None or report.patient_id != grant.patient_id:
        raise ValidationError("Grant or report is invalid.")
    if grant.revoked_at or grant.expires_at <= datetime.utcnow():
        raise PermissionDenied("Emergency grant is not active.")
    record_emergency_disclosure(session, admin, grant, "report", report.id)
    return report


def create_transfer(
    session: Session,
    user: User,
    *,
    patient_id: int,
    receiving_doctor_id: int,
    reason: str,
    items: list[tuple[str, int]],
) -> PatientTransfer:
    sender = require_approved_doctor(session, user)
    if receiving_doctor_id == sender.id:
        raise ValidationError("Cannot transfer to yourself.")
    recipient = session.get(Doctor, receiving_doctor_id)
    recipient_user = session.get(User, recipient.user_id) if recipient else None
    if (recipient is None or recipient.approval_status != ApprovalStatus.APPROVED or recipient_user is None
            or recipient_user.account_status != AccountStatus.ACTIVE):
        raise ValidationError("Receiving doctor not found.")
    if not items:
        raise ValidationError("Select at least one item.")
    if len(items) != len(set(items)):
        raise ValidationError("Transfer items must be unique.")
    if not (reason or "").strip():
        raise ValidationError("A transfer reason is required.")
    rel = active_relationship(session, sender.id, patient_id)
    if rel is None:
        raise PermissionDenied("No active relationship with this patient.")
    for kind, item_id in items:
        if kind == "report":
            report = session.get(MedicalReport, item_id)
            if report is None or report.patient_id != patient_id or not can_view_report(session, user, report):
                raise PermissionDenied("Not authorized to transfer every selected report.")
        elif kind == "observation":
            obs = session.get(PatientObservation, item_id)
            if obs is None or obs.patient_id != patient_id or not can_view_observation(session, user, obs):
                raise PermissionDenied("Not authorized to transfer every selected observation.")
        else:
            raise ValidationError("Unknown item type.")
    if not rel.allow_transfers and not rel.active:
        raise PermissionDenied("Transfer authorization is no longer active.")
    basis = "standing_authorization" if rel.allow_transfers else "patient_consent_required"
    status = TransferStatus.PENDING_RECIPIENT if rel.allow_transfers else TransferStatus.AWAITING_CONSENT
    transfer = PatientTransfer(
        patient_id=patient_id,
        sending_doctor_id=sender.id,
        receiving_doctor_id=receiving_doctor_id,
        reason=reason.strip(),
        authorization_basis=basis,
        status=status,
        patient_consented_at=datetime.utcnow() if rel.allow_transfers else None,
    )
    session.add(transfer)
    session.flush()
    for kind, item_id in items:
        session.add(PatientTransferItem(transfer_id=transfer.id, item_type=kind, item_id=item_id))
    log_access(session, actor_user_id=user.id, action="transfer.create", patient_id=patient_id, doctor_id=sender.id)
    return transfer


def consent_transfer(session: Session, user: User, transfer_id: int, accept: bool) -> PatientTransfer:
    patient = require_patient(session, user)
    transfer = session.get(PatientTransfer, transfer_id)
    if transfer is None or transfer.patient_id != patient.id:
        raise PermissionDenied("Transfer not found.")
    if transfer.status != TransferStatus.AWAITING_CONSENT:
        raise ValidationError("Transfer is not awaiting consent.")
    if accept:
        transfer.patient_consented_at = datetime.utcnow()
        transfer.status = TransferStatus.PENDING_RECIPIENT
        transfer.authorization_basis = "patient_consent"
    else:
        transfer.status = TransferStatus.REJECTED
        transfer.resolved_at = datetime.utcnow()
    session.flush()
    return transfer


def revoke_transfer(session: Session, user: User, transfer_id: int) -> PatientTransfer:
    """Revoke a consented transfer package without altering its source records."""
    patient = require_patient(session, user)
    transfer = session.get(PatientTransfer, transfer_id)
    if transfer is None or transfer.patient_id != patient.id:
        raise PermissionDenied("Transfer not found.")
    if transfer.status not in {TransferStatus.PENDING_RECIPIENT, TransferStatus.COMPLETED}:
        raise ValidationError("Transfer cannot be revoked in its current state.")
    transfer.status = TransferStatus.CANCELLED
    transfer.resolved_at = datetime.utcnow()
    for item in transfer.items:
        if item.item_type == "report":
            other_package = session.scalar(
                select(PatientTransferItem.id)
                .join(PatientTransfer, PatientTransfer.id == PatientTransferItem.transfer_id)
                .where(
                    PatientTransfer.id != transfer.id,
                    PatientTransfer.patient_id == transfer.patient_id,
                    PatientTransfer.receiving_doctor_id == transfer.receiving_doctor_id,
                    PatientTransfer.status == TransferStatus.COMPLETED,
                    PatientTransferItem.item_type == "report",
                    PatientTransferItem.item_id == item.item_id,
                )
            )
            if other_package:
                continue
            for grant in session.scalars(select(ReportAccessGrant).where(
                ReportAccessGrant.doctor_id == transfer.receiving_doctor_id,
                ReportAccessGrant.patient_id == transfer.patient_id,
                ReportAccessGrant.report_id == item.item_id,
                ReportAccessGrant.source == "transfer",
                ReportAccessGrant.active.is_(True),
            )):
                grant.active = False
                grant.revoked_at = datetime.utcnow()
    log_access(session, actor_user_id=user.id, action="transfer.revoked", patient_id=patient.id,
               doctor_id=transfer.receiving_doctor_id)
    session.flush()
    return transfer


def resolve_transfer(session: Session, user: User, transfer_id: int, accept: bool) -> PatientTransfer:
    doctor = require_approved_doctor(session, user)
    transfer = session.get(PatientTransfer, transfer_id)
    if transfer is None or transfer.receiving_doctor_id != doctor.id:
        raise PermissionDenied("Transfer not found.")
    if transfer.status == TransferStatus.AWAITING_CONSENT:
        raise PermissionDenied("Patient consent is required before resolving transfer.")
    if transfer.status != TransferStatus.PENDING_RECIPIENT:
        raise ValidationError("Transfer is not pending recipient action.")
    transfer.resolved_at = datetime.utcnow()
    if not accept:
        transfer.status = TransferStatus.REJECTED
        session.flush()
        return transfer
    transfer.status = TransferStatus.COMPLETED
    for item in transfer.items:
        if item.item_type == "report":
            session.add(
                ReportAccessGrant(
                    patient_id=transfer.patient_id,
                    doctor_id=doctor.id,
                    grant_type=GrantType.TRANSFER,
                    report_id=item.item_id,
                    active=True,
                    source="transfer",
                )
            )
    log_access(session, actor_user_id=user.id, action="transfer.completed", patient_id=transfer.patient_id, doctor_id=doctor.id)
    session.flush()
    return transfer


def submit_emergency_post_review(
    session: Session,
    admin: User,
    grant_id: int,
    *,
    is_justified: bool,
    governance_notes: str,
    corrective_action_required: bool = False,
) -> EmergencyPostReview:
    require_admin(admin)
    if not (governance_notes or "").strip():
        raise ValidationError("Governance notes are required for emergency post-access sign-off.")
    grant = session.get(EmergencyAccessGrant, grant_id)
    if grant is None:
        raise ValidationError("Emergency grant not found.")
    existing = session.scalar(select(EmergencyPostReview).where(EmergencyPostReview.grant_id == grant_id))
    if existing:
        raise ValidationError("Post-access review has already been submitted for this grant.")

    review = EmergencyPostReview(
        grant_id=grant_id,
        reviewer_admin_id=admin.id,
        is_justified=is_justified,
        governance_notes=governance_notes.strip(),
        corrective_action_required=corrective_action_required,
    )
    session.add(review)
    grant.post_review_status = "justified" if is_justified else ("escalated" if corrective_action_required else "violation")
    session.flush()
    log_audit(
        session,
        action="emergency.post_review",
        actor_user_id=admin.id,
        entity_type="emergency_grant",
        entity_id=grant.id,
        details={"is_justified": is_justified, "corrective_action": corrective_action_required},
    )
    return review


def list_pending_emergency_post_reviews(session: Session, admin: User) -> list[EmergencyAccessGrant]:
    require_admin(admin)
    return list(
        session.scalars(
            select(EmergencyAccessGrant)
            .where(EmergencyAccessGrant.post_review_status == "pending")
            .order_by(EmergencyAccessGrant.granted_at.desc())
        )
    )


def list_completed_emergency_post_reviews(session: Session, admin: User) -> list[EmergencyPostReview]:
    require_admin(admin)
    return list(
        session.scalars(
            select(EmergencyPostReview)
            .order_by(EmergencyPostReview.reviewed_at.desc())
        )
    )


def register_patient_proxy(
    session: Session,
    actor: User,
    *,
    patient_id: int,
    proxy_user_id: int,
    relationship_type: ProxyRelationship,
    scope: ProxyScope = ProxyScope.FULL_MANAGEMENT,
    authorization_document_ref: str,
    valid_to: datetime | None = None,
) -> PatientLegalProxy:
    actor = require_user(session, actor.id)
    patient = session.get(Patient, patient_id)
    if not patient:
        raise ValidationError("Patient not found.")
    proxy_user = session.get(User, proxy_user_id)
    if not proxy_user:
        raise ValidationError("Proxy user not found.")
    if actor.role == Role.ADMIN:
        require_admin(actor)
    else:
        owner = require_patient(session, actor)
        if owner.id != patient_id:
            raise PermissionDenied("Only the patient or an administrator can register a legal proxy.")
    if proxy_user.role != Role.PATIENT or proxy_user.account_status != AccountStatus.ACTIVE:
        raise ValidationError("A legal proxy must have an active patient account.")
    if not (authorization_document_ref or "").strip():
        raise ValidationError("Enter a reference for the legal authorization document.")
    if valid_to is not None and valid_to <= datetime.utcnow():
        raise ValidationError("Proxy authorization must expire in the future.")

    proxy = PatientLegalProxy(
        patient_id=patient_id,
        proxy_user_id=proxy_user_id,
        relationship_type=relationship_type,
        scope=scope,
        authorization_document_ref=authorization_document_ref.strip(),
        approved_by_admin_id=actor.id if actor.role == Role.ADMIN else None,
        valid_to=valid_to,
        active=True,
    )
    session.add(proxy)
    session.flush()
    log_audit(session, action="proxy.register", actor_user_id=actor.id, entity_type="patient_proxy", entity_id=proxy.id)
    return proxy


def revoke_patient_proxy(session: Session, actor: User, proxy_id: int) -> None:
    actor = require_user(session, actor.id)
    proxy = session.get(PatientLegalProxy, proxy_id)
    if not proxy or not proxy.active:
        raise ValidationError("Active proxy not found.")
    patient = session.get(Patient, proxy.patient_id)
    if actor.role == Role.ADMIN:
        require_admin(actor)
    else:
        owner = require_patient(session, actor)
        if patient is None or patient.id != owner.id:
            raise PermissionDenied("Only the patient or an administrator can revoke this proxy.")
    proxy.active = False
    proxy.revoked_at = datetime.utcnow()
    session.flush()
    log_audit(session, action="proxy.revoke", actor_user_id=actor.id, entity_type="patient_proxy", entity_id=proxy.id)


def list_proxies_for_patient(session: Session, user: User, patient_id: int) -> list[PatientLegalProxy]:
    actor = require_user(session, user.id)
    if actor.role == Role.ADMIN:
        require_admin(actor)
    elif require_patient(session, actor).id != patient_id:
        raise PermissionDenied("Cannot view another patient's proxy authorizations.")
    return list(
        session.scalars(
            select(PatientLegalProxy).where(PatientLegalProxy.patient_id == patient_id, PatientLegalProxy.active.is_(True))
        )
    )


def list_dependents_for_proxy_user(session: Session, proxy_user_id: int) -> list[Patient]:
    proxy_user = require_user(session, proxy_user_id)
    if proxy_user.account_status != AccountStatus.ACTIVE:
        raise PermissionDenied("Proxy account is not active.")
    proxies = list(
        session.scalars(
            select(PatientLegalProxy).where(
                PatientLegalProxy.proxy_user_id == proxy_user_id,
                PatientLegalProxy.active.is_(True),
                or_(PatientLegalProxy.valid_to.is_(None), PatientLegalProxy.valid_to > datetime.utcnow()),
            )
        )
    )
    patient_ids = [p.patient_id for p in proxies]
    if not patient_ids:
        return []
    return list(session.scalars(select(Patient).where(Patient.id.in_(patient_ids))))

