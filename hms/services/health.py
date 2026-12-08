from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from hms.audit import log_audit
from hms.errors import PermissionDenied, ValidationError
from hms.models import (
    AcknowledgementType,
    ClinicalAcknowledgement,
    ClinicalEntry,
    CorrectionRequest,
    CorrectionStatus,
    CriticalEscalationEvent,
    Doctor,
    DoctorPatientAccess,
    EscalationStatus,
    Notification,
    NotificationCategory,
    NotificationChannel,
    NurseAssignment,
    ObservationSource,
    ObservationType,
    ObservationVersion,
    Patient,
    MedicalReport,
    PatientObservation,
    ReviewStatus,
    Role,
    User,
)
from hms.services.auth import require_approved_doctor, require_patient, require_user
from hms.services import access as access_svc

RANGES = {
    "height": (30, 250, "cm"),
    "weight": (1, 500, "kg"),
    "temperature": (30, 45, "C"),
    "spo2": (50, 100, "%"),
    "heart_rate": (20, 250, "bpm"),
    "respiratory_rate": (4, 80, "breaths/min"),
    "glucose": (20, 600, "mg/dL"),
    "hba1c": (3, 20, "%"),
}


def update_patient_profile(session: Session, user: User, **fields) -> Patient:
    patient = require_patient(session, user)
    allowed = {
        "full_name",
        "date_of_birth",
        "sex",
        "phone",
        "address",
        "blood_group",
        "emergency_contact_name",
        "emergency_contact_phone",
    }
    for key, value in fields.items():
        if key not in allowed:
            raise ValidationError(f"Cannot update {key}.")
        setattr(patient, key, value)
    patient.updated_at = datetime.utcnow()
    session.flush()
    return patient


def add_clinical_entry(session: Session, user: User, patient_id: int, category: str, payload: dict) -> ClinicalEntry:
    actor = require_user(session, user.id)
    patient = session.get(Patient, patient_id)
    if patient is None:
        raise ValidationError("Patient not found.")
    if actor.role == Role.PATIENT:
        if patient.user_id != actor.id:
            raise PermissionDenied("Cannot edit another patient's history.")
    elif actor.role == Role.DOCTOR:
        doctor = access_svc._doctor_for(session, actor)
        if doctor is None or access_svc.active_relationship(session, doctor.id, patient_id) is None:
            raise PermissionDenied("Not authorized for this patient.")
    else:
        raise PermissionDenied("Administrators cannot edit clinical history.")
    if category not in {"allergy", "medication", "condition", "surgery", "general_history"}:
        raise ValidationError("Unknown history category.")
    entry = ClinicalEntry(patient_id=patient_id, category=category, payload=payload, author_user_id=actor.id)
    session.add(entry)
    session.flush()
    return entry


def latest_entries(session: Session, user: User, patient_id: int, category: str) -> list[ClinicalEntry]:
    actor = require_user(session, user.id)
    rows = list(session.scalars(
        select(ClinicalEntry)
        .where(ClinicalEntry.patient_id == patient_id, ClinicalEntry.category == category,
               ClinicalEntry.superseded_by_id.is_(None))
        .order_by(ClinicalEntry.created_at.desc())
    ))
    return [entry for entry in rows if access_svc.can_view_clinical_entry(session, actor, entry)]


def list_history_entries(session: Session, user: User, patient_id: int) -> list[ClinicalEntry]:
    actor = require_user(session, user.id)
    rows = list(session.scalars(
        select(ClinicalEntry)
        .where(ClinicalEntry.patient_id == patient_id, ClinicalEntry.superseded_by_id.is_(None))
        .order_by(ClinicalEntry.created_at.desc())
    ))
    return [entry for entry in rows if access_svc.can_view_clinical_entry(session, actor, entry)]


def _type(session: Session, code: str) -> ObservationType:
    row = session.scalar(select(ObservationType).where(ObservationType.code == code))
    if row is None:
        raise ValidationError("Unknown observation type.")
    return row


def convert_to_canonical_unit(code: str, value_numeric: float | None, unit: str | None) -> tuple[float | None, str | None, str | None]:
    if value_numeric is None:
        return None, unit, None
    u = (unit or "").strip().lower()
    if code == "weight":
        if u in {"lbs", "lb", "pound", "pounds"}:
            canonical = round(value_numeric * 0.45359237, 2)
            return canonical, "kg", "value * 0.45359237"
        return value_numeric, "kg", None
    elif code == "temperature":
        if u in {"f", "degf", "°f", "fahrenheit"}:
            canonical = round((value_numeric - 32) * 5 / 9, 2)
            return canonical, "C", "(value - 32) * 5 / 9"
        return value_numeric, "C", None
    elif code == "glucose":
        if u in {"mmol/l", "mmol"}:
            canonical = round(value_numeric * 18.0182, 1)
            return canonical, "mg/dL", "value * 18.0182"
        return value_numeric, "mg/dL", None
    elif code == "height":
        if u in {"in", "inch", "inches"}:
            canonical = round(value_numeric * 2.54, 1)
            return canonical, "cm", "value * 2.54"
        return value_numeric, "cm", None
    return value_numeric, unit, None


def check_critical_observation(code: str, canonical_val: float | None, payload: dict | None) -> tuple[bool, str | None]:
    if code == "glucose" and canonical_val is not None:
        if canonical_val < 40:
            return True, "CRITICAL LOW GLUCOSE (<40 mg/dL)"
        if canonical_val > 400:
            return True, "CRITICAL HIGH GLUCOSE (>400 mg/dL)"
    elif code == "spo2" and canonical_val is not None:
        if canonical_val < 85:
            return True, "CRITICAL HYPOXIA (SpO2 < 85%)"
    elif code == "temperature" and canonical_val is not None:
        if canonical_val < 32:
            return True, "CRITICAL HYPOTHERMIA (<32 C)"
        if canonical_val > 41:
            return True, "CRITICAL HYPERPYREXIA (>41 C)"
    elif code == "blood_pressure" and payload:
        sys = payload.get("systolic")
        dia = payload.get("diastolic")
        if isinstance(sys, (int, float)) and isinstance(dia, (int, float)):
            if sys >= 180 or dia >= 120:
                return True, "HYPERTENSIVE CRISIS (BP >= 180/120)"
    return False, None


def _validate_payload(code: str, value_numeric: float | None, payload: dict | None, unit: str | None) -> None:
    if code in RANGES:
        lo, hi, default_unit = RANGES[code]
        if value_numeric is None:
            raise ValidationError("A numeric value is required.")
        if not lo <= value_numeric <= hi:
            raise ValidationError(f"{code} must be between {lo} and {hi} {default_unit}.")
    if code == "blood_pressure":
        payload = payload or {}
        sys = payload.get("systolic")
        dia = payload.get("diastolic")
        if not isinstance(sys, (int, float)) or not isinstance(dia, (int, float)):
            raise ValidationError("Systolic and diastolic values are required.")
        if not (60 <= sys <= 250 and 30 <= dia <= 150):
            raise ValidationError("Blood pressure values are out of range.")
        if sys <= dia:
            raise ValidationError("Systolic must be greater than diastolic.")
    if code == "glucose":
        kind = (payload or {}).get("kind")
        if kind not in {"fasting", "post_meal", "random"}:
            raise ValidationError("Glucose kind must be fasting, post_meal, or random.")
    if code == "eye_prescription":
        payload = payload or {}
        for eye in ("right", "left"):
            block = payload.get(eye) or {}
            sph = block.get("sphere")
            cyl = block.get("cylinder")
            axis = block.get("axis")
            if sph is not None and not -30 <= float(sph) <= 30:
                raise ValidationError("Sphere is out of range.")
            if cyl is not None and not -15 <= float(cyl) <= 15:
                raise ValidationError("Cylinder is out of range.")
            if axis is not None and not 0 <= float(axis) <= 180:
                raise ValidationError("Axis must be between 0 and 180.")


def record_observation(
    session: Session,
    user: User,
    *,
    patient_id: int,
    type_code: str,
    measurement_at: datetime,
    value_numeric: float | None = None,
    value_text: str | None = None,
    unit: str | None = None,
    payload: dict | None = None,
    source: ObservationSource = ObservationSource.PATIENT,
    source_report_id: int | None = None,
) -> PatientObservation:
    actor = require_user(session, user.id)
    patient = session.get(Patient, patient_id)
    if patient is None:
        raise ValidationError("Patient not found.")
    if source == ObservationSource.PATIENT:
        if actor.role != Role.PATIENT or patient.user_id != actor.id:
            raise PermissionDenied("Only the patient can submit patient-entered observations.")
    elif source == ObservationSource.DOCTOR:
        doctor = access_svc._doctor_for(session, actor)
        doctor_ok = doctor is not None and access_svc.active_relationship(session, doctor.id, patient_id) is not None
        if not doctor_ok:
            raise PermissionDenied("Doctor is not authorized for this patient.")
    elif source == ObservationSource.REPORT_EXTRACTION:
        source_report = session.get(MedicalReport, source_report_id) if source_report_id else None
        patient_owner = actor.role == Role.PATIENT and patient.user_id == actor.id
        authorized_doctor = actor.role == Role.DOCTOR and source_report is not None and access_svc.can_view_report(
            session, actor, source_report
        )
        if (source_report is None or source_report.patient_id != patient_id
                or not (patient_owner or authorized_doctor)):
            raise PermissionDenied("Invalid extraction author.")
    elif source == ObservationSource.NURSE:
        assigned = session.scalar(select(NurseAssignment).where(
            NurseAssignment.nurse_user_id == actor.id,
            NurseAssignment.patient_id == patient_id,
            NurseAssignment.active.is_(True),
        ))
        if actor.role != Role.NURSE or actor.account_status.value != "active" or assigned is None:
            raise PermissionDenied("Nurse is not assigned to this patient.")
    else:
        raise PermissionDenied("Unknown observation source.")

    original_val = value_numeric
    original_unit = unit
    canonical_val, canonical_unit, formula = convert_to_canonical_unit(type_code, value_numeric, unit)
    _validate_payload(type_code, canonical_val, payload, canonical_unit)
    is_crit, crit_reason = check_critical_observation(type_code, canonical_val, payload)

    otype = _type(session, type_code)
    obs = PatientObservation(
        patient_id=patient_id,
        type_id=otype.id,
        source=source,
        author_user_id=actor.id,
        source_report_id=source_report_id,
        measurement_at=measurement_at,
        review_status=ReviewStatus.SUBMITTED,
        is_critical=is_crit,
    )
    session.add(obs)
    session.flush()
    version = ObservationVersion(
        observation_id=obs.id,
        version_no=1,
        value_numeric=canonical_val,
        value_text=value_text,
        unit=canonical_unit or otype.default_unit,
        payload=payload,
        author_user_id=actor.id,
        reason="initial",
        original_value_numeric=original_val,
        original_unit=original_unit,
        conversion_formula=formula,
    )
    session.add(version)
    session.flush()
    if is_crit:
        trigger_critical_escalation(session, obs, crit_reason or "Critical measurement")
    return obs


def current_version(session: Session, user: User, observation_id: int) -> ObservationVersion | None:
    observation = session.get(PatientObservation, observation_id)
    if observation is None:
        raise ValidationError("Observation not found.")
    if not access_svc.can_view_observation(session, user, observation):
        raise PermissionDenied("Not authorized to view this observation.")
    return session.scalar(
        select(ObservationVersion)
        .where(ObservationVersion.observation_id == observation_id)
        .order_by(ObservationVersion.version_no.desc())
    )


def request_correction(
    session: Session,
    user: User,
    observation_id: int,
    *,
    reason: str,
    proposed_numeric: float | None = None,
    proposed_text: str | None = None,
    proposed_unit: str | None = None,
    proposed_payload: dict | None = None,
) -> CorrectionRequest:
    actor = require_user(session, user.id)
    obs = session.get(PatientObservation, observation_id)
    if obs is None:
        raise ValidationError("Observation not found.")
    if actor.role == Role.PATIENT:
        patient = require_patient(session, actor)
        if obs.patient_id != patient.id:
            raise PermissionDenied("Cannot correct another patient's record.")
    elif actor.role == Role.DOCTOR:
        if not access_svc.can_view_observation(session, actor, obs):
            raise PermissionDenied("Not authorized.")
    else:
        raise PermissionDenied("Administrators cannot submit clinical corrections.")
    if not (reason or "").strip():
        raise ValidationError("A reason is required.")
    req = CorrectionRequest(
        observation_id=obs.id,
        requested_by=actor.id,
        proposed_numeric=proposed_numeric,
        proposed_text=proposed_text,
        proposed_unit=proposed_unit,
        proposed_payload=proposed_payload,
        reason=reason.strip(),
        status=CorrectionStatus.PENDING,
    )
    session.add(req)
    obs.review_status = ReviewStatus.REQUIRES_CORRECTION
    session.flush()
    return req


def review_correction(session: Session, user: User, request_id: int, accept: bool, note: str | None = None) -> CorrectionRequest:
    doctor_user = user
    require_approved_doctor(session, doctor_user)
    req = session.get(CorrectionRequest, request_id)
    if req is None or req.status != CorrectionStatus.PENDING:
        raise ValidationError("Correction request is not pending.")
    obs = session.get(PatientObservation, req.observation_id)
    if obs is None or not access_svc.can_view_observation(session, doctor_user, obs):
        raise PermissionDenied("Not authorized to review this observation.")
    req.reviewer_id = doctor_user.id
    req.reviewed_at = datetime.utcnow()
    if accept:
        latest = current_version(session, doctor_user, obs.id)
        type_code = obs.type.code
        canonical_value, canonical_unit, formula = convert_to_canonical_unit(
            type_code, req.proposed_numeric, req.proposed_unit or (latest.unit if latest else None)
        )
        payload = req.proposed_payload if req.proposed_payload is not None else (latest.payload if latest else None)
        _validate_payload(type_code, canonical_value, payload, canonical_unit)
        is_critical, critical_reason = check_critical_observation(type_code, canonical_value, payload)
        previous_critical = obs.is_critical
        next_no = (latest.version_no if latest else 0) + 1
        version = ObservationVersion(
            observation_id=obs.id,
            version_no=next_no,
            value_numeric=canonical_value,
            value_text=req.proposed_text,
            unit=canonical_unit,
            payload=payload,
            author_user_id=req.requested_by,
            reason=req.reason,
            original_value_numeric=req.proposed_numeric,
            original_unit=req.proposed_unit,
            conversion_formula=formula,
        )
        session.add(version)
        session.flush()
        req.created_version_id = version.id
        req.status = CorrectionStatus.ACCEPTED
        obs.review_status = ReviewStatus.CLINICALLY_REVIEWED
        obs.reviewed_by = doctor_user.id
        obs.reviewed_at = datetime.utcnow()
        obs.is_critical = is_critical
        if is_critical and not previous_critical:
            trigger_critical_escalation(session, obs, critical_reason or "Critical corrected measurement")
        elif previous_critical and not is_critical:
            for event in session.scalars(select(CriticalEscalationEvent).where(
                CriticalEscalationEvent.observation_id == obs.id,
                CriticalEscalationEvent.status == EscalationStatus.PENDING,
            )):
                event.status = EscalationStatus.ACKNOWLEDGED
                event.acknowledged_at = datetime.utcnow()
                event.notes = (event.notes or "") + " [closed after doctor-approved correction]"
    else:
        req.status = CorrectionStatus.REJECTED
        obs.review_status = ReviewStatus.SUBMITTED
    session.flush()
    return req


def review_observation(session: Session, user: User, observation_id: int, status: ReviewStatus) -> PatientObservation:
    require_approved_doctor(session, user)
    obs = session.get(PatientObservation, observation_id)
    if obs is None or not access_svc.can_view_observation(session, user, obs):
        raise PermissionDenied("Not authorized.")
    if status not in {ReviewStatus.CLINICALLY_REVIEWED, ReviewStatus.REQUIRES_CORRECTION}:
        raise ValidationError("Invalid review status.")
    obs.review_status = status
    obs.reviewed_by = user.id
    obs.reviewed_at = datetime.utcnow()
    session.flush()
    return obs


def list_observations(session: Session, user: User, patient_id: int) -> list[PatientObservation]:
    actor = require_user(session, user.id)
    rows = list(
        session.scalars(
            select(PatientObservation)
            .where(PatientObservation.patient_id == patient_id)
            .order_by(PatientObservation.measurement_at.desc())
        )
    )
    visible = [obs for obs in rows if access_svc.can_view_observation(session, actor, obs)]
    if not visible and not access_svc.can_view_relationship_identifier(session, actor, patient_id):
        raise PermissionDenied("Not authorized to view observations for this patient.")
    return visible


def trigger_critical_escalation(
    session: Session,
    obs: PatientObservation,
    reason: str,
) -> CriticalEscalationEvent:
    rel = session.scalar(
        select(DoctorPatientAccess)
        .where(DoctorPatientAccess.patient_id == obs.patient_id, DoctorPatientAccess.active.is_(True))
        .order_by(DoctorPatientAccess.created_at.asc())
    )
    primary_doctor_id = rel.doctor_id if rel else None
    event = CriticalEscalationEvent(
        observation_id=obs.id,
        patient_id=obs.patient_id,
        primary_doctor_id=primary_doctor_id,
        escalation_level=1,
        status=EscalationStatus.PENDING,
        notes=reason,
    )
    session.add(event)
    session.flush()
    if primary_doctor_id:
        doc = session.get(Doctor, primary_doctor_id)
        doctor_user = session.get(User, doc.user_id) if doc else None
        if doc and doctor_user and access_svc.can_view_observation(session, doctor_user, obs):
            session.add(
                Notification(
                    recipient_user_id=doc.user_id,
                    title="CRITICAL OBSERVATION ALERT",
                    message=f"Critical finding for patient #{obs.patient_id}: {reason}",
                    category=NotificationCategory.CRITICAL_ALERT,
                    channel=NotificationChannel.IN_APP,
                )
            )
            session.flush()
    log_audit(
        session,
        action="critical.escalation.triggered",
        actor_user_id=obs.author_user_id,
        entity_type="observation",
        entity_id=obs.id,
        details={"reason": reason, "primary_doctor_id": primary_doctor_id},
    )
    return event


def record_digital_acknowledgement(
    session: Session,
    user: User,
    *,
    entity_type: str,
    entity_id: int,
    notes: str | None = None,
) -> ClinicalAcknowledgement:
    actor = require_user(session, user.id)
    require_approved_doctor(session, actor)
    if entity_type != "observation":
        raise ValidationError("Only observation acknowledgements are supported here.")
    observation = session.get(PatientObservation, entity_id)
    if observation is None or not access_svc.can_view_observation(session, actor, observation):
        raise PermissionDenied("Not authorized to acknowledge this observation.")
    ack = ClinicalAcknowledgement(
        entity_type=entity_type,
        entity_id=entity_id,
        ack_type=AcknowledgementType.DIGITAL,
        acknowledged_by_user_id=actor.id,
        notes=notes,
    )
    session.add(ack)
    if entity_type == "observation":
        event = session.scalar(
            select(CriticalEscalationEvent)
            .where(CriticalEscalationEvent.observation_id == entity_id, CriticalEscalationEvent.status == EscalationStatus.PENDING)
        )
        if event:
            event.status = EscalationStatus.ACKNOWLEDGED
            event.acknowledged_at = datetime.utcnow()
    session.flush()
    log_audit(session, action="clinical.ack.digital", actor_user_id=actor.id, entity_type=entity_type, entity_id=entity_id)
    return ack


def record_verbal_acknowledgement(
    session: Session,
    user: User,
    *,
    entity_type: str,
    entity_id: int,
    counterparty_name: str,
    notes: str | None = None,
    channel: str = "phone",
) -> ClinicalAcknowledgement:
    actor = require_user(session, user.id)
    require_approved_doctor(session, actor)
    if entity_type != "observation":
        raise ValidationError("Only observation acknowledgements are supported here.")
    observation = session.get(PatientObservation, entity_id)
    if observation is None or not access_svc.can_view_observation(session, actor, observation):
        raise PermissionDenied("Not authorized to acknowledge this observation.")
    ack_type = AcknowledgementType.VERBAL_PHONE if channel == "phone" else AcknowledgementType.VERBAL_IN_PERSON
    ack = ClinicalAcknowledgement(
        entity_type=entity_type,
        entity_id=entity_id,
        ack_type=ack_type,
        acknowledged_by_user_id=actor.id,
        counterparty_name=counterparty_name,
        notes=notes,
    )
    session.add(ack)
    if entity_type == "observation":
        event = session.scalar(
            select(CriticalEscalationEvent)
            .where(CriticalEscalationEvent.observation_id == entity_id, CriticalEscalationEvent.status == EscalationStatus.PENDING)
        )
        if event:
            event.status = EscalationStatus.ACKNOWLEDGED
            event.acknowledged_at = datetime.utcnow()
    session.flush()
    log_audit(
        session,
        action="clinical.ack.verbal",
        actor_user_id=actor.id,
        entity_type=entity_type,
        entity_id=entity_id,
        details={"counterparty": counterparty_name, "channel": channel},
    )
    return ack


def list_pending_critical_alerts(session: Session, doctor_user: User) -> list[CriticalEscalationEvent]:
    doc = require_approved_doctor(session, doctor_user)
    rows = list(
        session.scalars(
            select(CriticalEscalationEvent)
            .where(
                CriticalEscalationEvent.primary_doctor_id == doc.id,
                CriticalEscalationEvent.status == EscalationStatus.PENDING,
            )
            .order_by(CriticalEscalationEvent.triggered_at.desc())
        )
    )
    return [
        event for event in rows
        if (observation := session.get(PatientObservation, event.observation_id)) is not None
        and access_svc.can_view_observation(session, doctor_user, observation)
    ]

