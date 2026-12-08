from __future__ import annotations

from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path

from PIL import Image
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from hms.audit import log_access, log_audit
from hms.config import Settings
from hms.errors import PermissionDenied, ValidationError
from hms.files import store_file
from hms.models import (
    AIModelRegistry, AccountStatus, DiagnosticBooking, DiagnosticResult, DiagnosticSlot,
    DiagnosticResultAccessGrant, DiagnosticResultVersion, DiagnosticService,
    Doctor, DoctorPatientAccess, Patient, Role, User,
)
from hms.services.auth import require_admin, require_approved_doctor, require_patient
from hms.services.access import PERMISSION_DURATIONS
from hms.services.sensitivity import has_restricted_access


BOOKING_TRANSITIONS = {
    "booked": {"checked_in", "cancelled"},
    "checked_in": {"in_progress", "cancelled"},
    "in_progress": {"completed", "cancelled"},
    "completed": set(),
    "result_uploaded": set(),
    "cancelled": set(),
}


def update_booking_status(session: Session, admin: User, booking_id: int, status: str) -> DiagnosticBooking:
    require_admin(admin)
    booking = session.get(DiagnosticBooking, booking_id)
    if not booking or status not in BOOKING_TRANSITIONS.get(booking.status, set()):
        raise ValidationError("This diagnostic booking status transition is not allowed.")
    booking.status = status
    now = datetime.utcnow()
    if status == "checked_in" and booking.checked_in_at is None:
        booking.checked_in_at = now
    if status == "completed":
        booking.completed_at = now
    if status == "cancelled":
        slot = session.get(DiagnosticSlot, booking.slot_id)
        if slot:
            slot.reserved_count = max(0, slot.reserved_count - 1)
    log_audit(session, action=f"diagnostic.booking_{status}", actor_user_id=admin.id,
              entity_type="diagnostic_booking", entity_id=booking.id)
    session.flush()
    return booking


def _validate_readings(service: DiagnosticService, readings: dict | None) -> dict | None:
    if readings is None:
        return None
    if not isinstance(readings, dict):
        raise ValidationError("Structured laboratory readings must be a mapping.")
    cleaned = dict(readings)
    for key, value in cleaned.items():
        if key == "diabetes_features":
            from hms.ml.inference import validate_diabetes_features
            cleaned[key] = validate_diabetes_features(value)
            continue
        if not isinstance(value, dict) or "value" not in value or "unit" not in value:
            raise ValidationError(f"Reading {key} must include a numeric value and unit.")
        try:
            numeric = float(value["value"])
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"Reading {key} must be numeric.") from exc
        if not __import__("math").isfinite(numeric) or numeric <= 0:
            raise ValidationError(f"Reading {key} must be a finite value greater than zero.")
        unit = str(value["unit"]).strip()
        if not unit:
            raise ValidationError(f"Reading {key} must include a unit.")
        if key == "hba1c" and unit != "%":
            raise ValidationError("HbA1c must be entered as percent (%).")
        if key == "blood_glucose" and unit not in {"mg/dL", "mmol/L"}:
            raise ValidationError("Blood glucose unit must be mg/dL or mmol/L.")
        row = {"value": numeric, "unit": unit}
        if key == "blood_glucose" and unit == "mmol/L":
            row["canonical_value"] = numeric * 18.0182
            row["canonical_unit"] = "mg/dL"
        elif key == "blood_glucose" and unit == "mg/dL":
            row["canonical_value"] = numeric
            row["canonical_unit"] = "mg/dL"
        cleaned[key] = row
    if "diabetes" in (service.code + " " + service.name).lower():
        for key in ("hba1c", "blood_glucose", "diabetes_features"):
            if key not in cleaned:
                raise ValidationError("Diabetes tests require HbA1c, blood glucose, and verified diabetes model inputs.")
        features = cleaned["diabetes_features"]
        if abs(features["HbA1c_level"] - cleaned["hba1c"]["value"]) > 1e-6:
            raise ValidationError("Diabetes model HbA1c must match the stored laboratory reading.")
        glucose = cleaned["blood_glucose"].get("canonical_value", cleaned["blood_glucose"]["value"])
        if abs(features["blood_glucose_level"] - glucose) > 1e-6:
            raise ValidationError("Diabetes model blood glucose must match the canonical laboratory reading.")
    return cleaned


def _validate_image(data: bytes) -> None:
    try:
        with Image.open(BytesIO(data)) as image:
            image.verify()
        with Image.open(BytesIO(data)) as image:
            if image.width < 1 or image.height < 1:
                raise ValueError("empty image")
            image.convert("RGB")
    except Exception as exc:
        raise ValidationError("The image is corrupt or cannot be decoded.") from exc


def _record_version(session: Session, result: DiagnosticResult, actor: User, note: str | None) -> DiagnosticResultVersion:
    latest = session.scalar(select(DiagnosticResultVersion).where(
        DiagnosticResultVersion.result_id == result.id
    ).order_by(DiagnosticResultVersion.version_number.desc()))
    version = DiagnosticResultVersion(
        result_id=result.id, version_number=(latest.version_number + 1 if latest else 1),
        result_text=result.result_text, result_type=result.result_type, test_date=result.test_date,
        image_path=result.image_path, readings=result.readings,
        edited_by_user_id=actor.id, edit_note=note,
    )
    session.add(version)
    session.flush()
    return version


def save_result(
    session: Session,
    settings: Settings,
    admin: User,
    booking_id: int,
    *,
    test_date: date,
    result_text: str | None = None,
    image_filename: str | None = None,
    image_bytes: bytes | None = None,
    readings: dict | None = None,
    edit_note: str = "",
) -> DiagnosticResult:
    require_admin(admin)
    booking = session.get(DiagnosticBooking, booking_id)
    service = session.get(DiagnosticService, booking.service_id) if booking else None
    if not booking or not service or booking.status not in {"checked_in", "in_progress", "completed", "result_uploaded"}:
        raise ValidationError("Check in or start this diagnostic booking before entering its result.")
    if not isinstance(test_date, date):
        raise ValidationError("Enter the date the diagnostic test was performed.")

    image_path = None
    if image_bytes is not None:
        if service.service_type != "imaging" or not image_filename:
            raise ValidationError("Image files can only be uploaded for an imaging booking.")
        _validate_image(image_bytes)
        service_label = f"{service.code} {service.name}".lower()
        if "brain" in service_label or "mri" in service_label:
            from hms.ml.inference import assess_brain_mri_image
            accepted, message = assess_brain_mri_image(image_bytes)
            if not accepted:
                raise ValidationError(message)
        elif any(term in service_label for term in ("lung", "chest", "x-ray", "xray")):
            from hms.ml.inference import assess_lung_xray_image
            accepted, message = assess_lung_xray_image(image_bytes)
            if not accepted:
                raise ValidationError(message)
        image_path, _, _ = store_file(settings, booking.patient_id, image_filename, image_bytes)
        result_type = "image"
    elif readings is not None:
        if service.service_type != "laboratory":
            raise ValidationError("Structured readings can only be entered for a laboratory booking.")
        readings = _validate_readings(service, readings)
        result_type = "structured"
    else:
        result_text = (result_text or "").strip()
        if not result_text:
            raise ValidationError("Enter result text, structured readings, or an image file.")
        result_type = "text"

    result = session.scalar(select(DiagnosticResult).where(DiagnosticResult.booking_id == booking.id))
    is_correction = result is not None
    stored_result_text = ((result_text or "").strip()
                          or ("Image result attached." if image_path else None)
                          or ("Structured laboratory readings entered." if readings is not None else None))
    if result is None:
        result = DiagnosticResult(booking_id=booking.id, entered_by_user_id=admin.id,
                                  result_text=stored_result_text, result_type=result_type,
                                  test_date=test_date, image_path=str(image_path) if image_path else None,
                                  readings=readings, uploaded_at=datetime.utcnow(),
                                  status="pending_verification")
        session.add(result)
        session.flush()
    result.entered_by_user_id = admin.id
    result.result_text = stored_result_text
    result.result_type = result_type
    result.test_date = test_date
    result.image_path = str(image_path) if image_path else None
    result.readings = readings
    result.uploaded_at = datetime.utcnow()
    result.status = "pending_verification"
    result.verified_by_user_id = None
    result.verified_at = None
    result.released_at = None
    booking.status = "result_uploaded"
    booking.completed_at = booking.completed_at or datetime.utcnow()
    session.flush()
    _record_version(session, result, admin, edit_note.strip() if is_correction else "Initial result upload")
    log_audit(session, action="diagnostic.result_corrected" if is_correction else "diagnostic.result_uploaded",
              actor_user_id=admin.id, entity_type="diagnostic_result", entity_id=result.id,
              details={"booking_id": booking.id, "result_type": result_type, "test_date": test_date.isoformat()})
    return result


def patient_results(session: Session, user: User) -> list[tuple[DiagnosticBooking, DiagnosticService, DiagnosticResult | None]]:
    patient = require_patient(session, user)
    bookings = list(session.scalars(select(DiagnosticBooking).where(
        DiagnosticBooking.patient_id == patient.id
    ).order_by(DiagnosticBooking.starts_at.desc())))
    rows = []
    for booking in bookings:
        service = session.get(DiagnosticService, booking.service_id)
        result = session.scalar(select(DiagnosticResult).where(DiagnosticResult.booking_id == booking.id))
        rows.append((booking, service, result))
    return rows


def grant_result_access(session: Session, user: User, doctor_id: int, result_id: int, duration: str) -> DiagnosticResultAccessGrant:
    patient = require_patient(session, user)
    result = session.get(DiagnosticResult, result_id)
    booking = session.get(DiagnosticBooking, result.booking_id) if result else None
    doctor = session.get(Doctor, doctor_id)
    doctor_user = session.get(User, doctor.user_id) if doctor else None
    relationship = session.scalar(select(DoctorPatientAccess.id).where(
        DoctorPatientAccess.patient_id == patient.id,
        DoctorPatientAccess.doctor_id == doctor_id,
        DoctorPatientAccess.active.is_(True),
    ))
    if not result or not booking or booking.patient_id != patient.id:
        raise PermissionDenied("Diagnostic result not found for your account.")
    if not doctor or doctor.approval_status.value != "approved" or not doctor_user or doctor_user.account_status != AccountStatus.ACTIVE or not relationship:
        raise PermissionDenied("An active care relationship with an approved doctor is required.")
    if duration not in PERMISSION_DURATIONS:
        raise ValidationError("Choose a supported permission duration.")
    expires_at = datetime.utcnow() + PERMISSION_DURATIONS[duration] if PERMISSION_DURATIONS[duration] else None
    grant = DiagnosticResultAccessGrant(patient_id=patient.id, doctor_id=doctor_id,
        result_id=result.id, granted_by_user_id=user.id, expires_at=expires_at)
    session.add(grant)
    session.flush()
    log_access(session, actor_user_id=user.id, action="diagnostic_result.access_granted",
               patient_id=patient.id, doctor_id=doctor_id,
               details={"result_id": result.id, "grant_id": grant.id,
                        "expires_at": expires_at.isoformat() if expires_at else None})
    log_audit(session, action="diagnostic_result.access_granted", actor_user_id=user.id,
              entity_type="diagnostic_result_access_grant", entity_id=grant.id)
    return grant


def revoke_result_access(session: Session, user: User, grant_id: int) -> None:
    patient = require_patient(session, user)
    grant = session.get(DiagnosticResultAccessGrant, grant_id)
    if not grant or grant.patient_id != patient.id:
        raise PermissionDenied("Diagnostic result permission not found.")
    if grant.revoked_at is None:
        grant.revoked_at = datetime.utcnow()
        log_access(session, actor_user_id=user.id, action="diagnostic_result.access_revoked",
                   patient_id=patient.id, doctor_id=grant.doctor_id,
                   details={"result_id": grant.result_id, "grant_id": grant.id})
        log_audit(session, action="diagnostic_result.access_revoked", actor_user_id=user.id,
                  entity_type="diagnostic_result_access_grant", entity_id=grant.id)
        session.flush()


def _doctor_for_result(session: Session, user: User, booking: DiagnosticBooking) -> Doctor:
    doctor = require_approved_doctor(session, user)
    relationship = session.scalar(select(DoctorPatientAccess.id).where(
        DoctorPatientAccess.patient_id == booking.patient_id,
        DoctorPatientAccess.doctor_id == doctor.id,
        DoctorPatientAccess.active.is_(True),
    ))
    grant = session.scalar(select(DiagnosticResultAccessGrant).where(
        DiagnosticResultAccessGrant.patient_id == booking.patient_id,
        DiagnosticResultAccessGrant.doctor_id == doctor.id,
        DiagnosticResultAccessGrant.result_id == session.scalar(select(DiagnosticResult.id).where(
            DiagnosticResult.booking_id == booking.id)),
        DiagnosticResultAccessGrant.revoked_at.is_(None),
        (DiagnosticResultAccessGrant.expires_at.is_(None)
         | (DiagnosticResultAccessGrant.expires_at > datetime.utcnow())),
    ).order_by(DiagnosticResultAccessGrant.created_at.desc()))
    if not relationship or not grant:
        raise PermissionDenied("Active patient-doctor relationship and unexpired patient permission are required.")
    result = session.get(DiagnosticResult, grant.result_id)
    if result is None:
        raise PermissionDenied("Diagnostic result is no longer available.")
    if result.sensitivity in {"restricted", "highly_restricted"} and not has_restricted_access(
        session, doctor.id, booking.patient_id, "diagnostic_result", result.id, record_audit=True
    ):
        raise PermissionDenied("Restricted diagnostic result permission is missing or expired.")
    return doctor


def doctor_accessible_results(session: Session, user: User) -> list[tuple[DiagnosticBooking, DiagnosticService, DiagnosticResult]]:
    doctor = require_approved_doctor(session, user)
    grants = list(session.scalars(select(DiagnosticResultAccessGrant).where(
        DiagnosticResultAccessGrant.doctor_id == doctor.id,
        DiagnosticResultAccessGrant.revoked_at.is_(None),
        (DiagnosticResultAccessGrant.expires_at.is_(None)
         | (DiagnosticResultAccessGrant.expires_at > datetime.utcnow())),
    )))
    results = []
    for grant in grants:
        result = session.get(DiagnosticResult, grant.result_id)
        booking = session.get(DiagnosticBooking, result.booking_id) if result else None
        service = session.get(DiagnosticService, booking.service_id) if booking else None
        if not result or not booking or not service:
            continue
        try:
            _doctor_for_result(session, user, booking)
        except PermissionDenied:
            continue
        if booking.status not in {"result_uploaded", "completed"}:
            continue
        results.append((booking, service, result))
    results.sort(key=lambda row: row[0].starts_at, reverse=True)
    return results


def read_result_image(session: Session, settings: Settings, user: User, result_id: int) -> bytes:
    result = session.get(DiagnosticResult, result_id)
    booking = session.get(DiagnosticBooking, result.booking_id) if result else None
    if not result or not booking or not result.image_path:
        raise ValidationError("Diagnostic image is unavailable.")
    if user.role == Role.PATIENT:
        patient = require_patient(session, user)
        if patient.id != booking.patient_id:
            raise PermissionDenied("Diagnostic image is not part of your record.")
    elif user.role == Role.DOCTOR:
        _doctor_for_result(session, user, booking)
    elif user.role == Role.ADMIN:
        require_admin(user)
    else:
        raise PermissionDenied("This role cannot access diagnostic images.")
    path = Path(result.image_path).resolve()
    root = settings.upload_dir.resolve()
    if root not in path.parents or not path.is_file():
        raise ValidationError("Stored diagnostic image could not be found.")
    if user.role == Role.DOCTOR:
        doctor = require_approved_doctor(session, user)
        log_access(session, actor_user_id=user.id, action="diagnostic_result.image_accessed",
                   patient_id=booking.patient_id, doctor_id=doctor.id,
                   details={"result_id": result.id})
    return path.read_bytes()


def list_model_registry(session: Session) -> list[AIModelRegistry]:
    return list(session.scalars(select(AIModelRegistry).order_by(AIModelRegistry.name)))


def set_model_active(session: Session, admin: User, model_id: int, active: bool, version: str | None = None) -> AIModelRegistry:
    require_admin(admin)
    model = session.get(AIModelRegistry, model_id)
    if not model:
        raise ValidationError("AI model registry entry not found.")
    if active:
        if model.model_key == "lung_densenet201":
            raise ValidationError(
                "DenseNet201 remains experimental: the supplied notebook used augmented validation/test input, "
                "evaluated one test batch only, and did not expose verified class labels. Re-evaluate the complete "
                "test set with corrected splits and provide the actual class mapping before activation."
            )
        if not version or not version.strip() or not model.class_labels:
            raise ValidationError("A model version and verified class labels are required before activation.")
        from hms.ml.inference import load_model
        model.version = version.strip()
        model.active = True
        try:
            load_model(model)
        except Exception:
            model.active = False
            raise
        prior_note = model.availability_note or ""
        status_note = "Artifact loaded and output schema checked; clinical validity is not established."
        model.availability_note = f"{prior_note} {status_note}".strip()
    else:
        model.active = False
        model.availability_note = "Disabled by administrator."
    log_audit(session, action="ai.model_activated" if active else "ai.model_deactivated",
              actor_user_id=admin.id, entity_type="ai_model_registry", entity_id=model.id,
              details={"model_key": model.model_key, "version": model.version})
    session.flush()
    return model
