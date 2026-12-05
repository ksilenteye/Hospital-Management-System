from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from hms.audit import log_audit
from hms.codes import unique_code
from hms.errors import HMSError, PermissionDenied, ValidationError
from hms.models import (
    AccountStatus, ApprovalStatus, Doctor, DoctorSpecialization, Patient,
    PatientDuplicateReview, PasswordResetToken, Role, Specialization,
    StaffInvitation, User,
)
from hms.security import hash_password, validate_password_strength, verify_password
from hms.services.auth import _ensure_unique_email, _normalize_email, require_admin, require_user


INVITATION_TTL = timedelta(hours=72)
PASSWORD_RESET_TTL = timedelta(minutes=30)


def _token_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def create_doctor_invitation(
    session: Session, admin: User, *, email: str, full_name: str, license_number: str,
    qualification: str | None = None, phone: str | None = None,
    department: str | None = None, specialization_ids: list[int] | None = None,
) -> tuple[StaffInvitation, str]:
    require_admin(admin)
    email = _normalize_email(email)
    _ensure_unique_email(session, email)
    full_name, license_number = (full_name or "").strip(), (license_number or "").strip()
    if not full_name or not license_number:
        raise ValidationError("Doctor name and license number are required.")
    ids = sorted(set(specialization_ids or []))
    if ids:
        existing = set(session.scalars(select(Specialization.id).where(Specialization.id.in_(ids))))
        if existing != set(ids):
            raise ValidationError("One or more selected specializations are unavailable.")
    # Expired or used invitations remain for audit; only one live invite per email is allowed.
    now = datetime.utcnow()
    active = session.scalar(select(StaffInvitation).where(
        StaffInvitation.email == email, StaffInvitation.used_at.is_(None), StaffInvitation.expires_at > now
    ))
    if active:
        raise ValidationError("An active invitation already exists for this email.")
    raw = secrets.token_urlsafe(32)
    invite = StaffInvitation(
        email=email, token_hash=_token_hash(raw), role=Role.DOCTOR, full_name=full_name,
        license_number=license_number, qualification=(qualification or "").strip() or None,
        phone=(phone or "").strip() or None, department=(department or "").strip() or None,
        specialization_ids=ids, created_by_user_id=admin.id, expires_at=now + INVITATION_TTL,
    )
    session.add(invite)
    session.flush()
    log_audit(session, action="staff.invitation_created", actor_user_id=admin.id,
              entity_type="staff_invitation", entity_id=invite.id, details={"role": Role.DOCTOR.value})
    return invite, raw


def doctor_invitation_details(session: Session, token: str) -> dict[str, str]:
    """Return only the invited doctor's display name and login email for a live token."""
    raw = (token or "").strip()
    invite = session.scalar(select(StaffInvitation).where(StaffInvitation.token_hash == _token_hash(raw)))
    now = datetime.utcnow()
    if invite is None or invite.role != Role.DOCTOR or invite.used_at is not None or invite.expires_at <= now:
        raise ValidationError("Invitation is invalid, expired, or already used.")
    return {"full_name": invite.full_name, "email": invite.email}


def accept_doctor_invitation(session: Session, token: str, password: str) -> Doctor:
    raw = (token or "").strip()
    invite = session.scalar(select(StaffInvitation).where(StaffInvitation.token_hash == _token_hash(raw)))
    now = datetime.utcnow()
    if invite is None or invite.role != Role.DOCTOR or invite.used_at is not None or invite.expires_at <= now:
        raise ValidationError("Invitation is invalid, expired, or already used.")
    err = validate_password_strength(password)
    if err:
        raise ValidationError(err)
    try:
        with session.begin_nested():
            claimed = session.execute(update(StaffInvitation).where(
                StaffInvitation.id == invite.id, StaffInvitation.used_at.is_(None),
                StaffInvitation.expires_at > now,
            ).values(used_at=now))
            if claimed.rowcount != 1:
                raise ValidationError("Invitation is invalid, expired, or already used.")
            _ensure_unique_email(session, invite.email)
            user = User(email=invite.email, password_hash=hash_password(password), role=Role.DOCTOR,
                        account_status=AccountStatus.PENDING)
            session.add(user)
            session.flush()
            doctor = Doctor(
                user_id=user.id, doctor_code=unique_code(session, Doctor, "doctor_code", "DOC"),
                full_name=invite.full_name, license_number=invite.license_number,
                qualification=invite.qualification, phone=invite.phone, department=invite.department,
                approval_status=ApprovalStatus.PENDING,
            )
            session.add(doctor)
            session.flush()
            for spec_id in invite.specialization_ids:
                session.add(DoctorSpecialization(doctor_id=doctor.id, specialization_id=spec_id))
            log_audit(session, action="staff.invitation_accepted", actor_user_id=user.id,
                      entity_type="doctor", entity_id=doctor.id)
        return doctor
    except IntegrityError as exc:
        raise ValidationError("Invitation was already used or the account was created concurrently.") from exc


def change_password(session: Session, user_id: int, current_password: str, new_password: str) -> None:
    user = require_user(session, user_id)
    if not verify_password(user.password_hash, current_password or ""):
        raise PermissionDenied("Current password is incorrect.")
    err = validate_password_strength(new_password)
    if err:
        raise ValidationError(err)
    user.password_hash = hash_password(new_password)
    user.session_version += 1
    user.updated_at = datetime.utcnow()
    for token in session.scalars(select(PasswordResetToken).where(
        PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None)
    )):
        token.used_at = datetime.utcnow()
    log_audit(session, action="auth.password_changed", actor_user_id=user.id,
              entity_type="user", entity_id=user.id)
    session.flush()


def issue_password_reset(session: Session, email: str) -> str | None:
    normalized = (email or "").strip().lower()
    if "@" not in normalized:
        return None
    user = session.scalar(select(User).where(User.email == normalized))
    if user is None or user.account_status in {AccountStatus.SUSPENDED, AccountStatus.REJECTED}:
        return None
    now = datetime.utcnow()
    for old in session.scalars(select(PasswordResetToken).where(
        PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None)
    )):
        old.used_at = now
    raw = secrets.token_urlsafe(32)
    session.add(PasswordResetToken(user_id=user.id, token_hash=_token_hash(raw),
                                   expires_at=now + PASSWORD_RESET_TTL))
    log_audit(session, action="auth.password_reset_requested", actor_user_id=None,
              entity_type="user", entity_id=user.id)
    session.flush()
    return raw


def reset_password(session: Session, token: str, new_password: str) -> None:
    invite_token = (token or "").strip()
    row = session.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == _token_hash(invite_token)))
    now = datetime.utcnow()
    if row is None or row.used_at is not None or row.expires_at <= now:
        raise ValidationError("Reset link is invalid, expired, or already used.")
    err = validate_password_strength(new_password)
    if err:
        raise ValidationError(err)
    user = session.get(User, row.user_id)
    if user is None or user.account_status in {AccountStatus.SUSPENDED, AccountStatus.REJECTED}:
        raise ValidationError("This account cannot reset its password.")
    claimed = session.execute(update(PasswordResetToken).where(
        PasswordResetToken.id == row.id, PasswordResetToken.used_at.is_(None),
        PasswordResetToken.expires_at > now,
    ).values(used_at=now))
    if claimed.rowcount != 1:
        raise ValidationError("Reset link is invalid, expired, or already used.")
    user.password_hash = hash_password(new_password)
    user.session_version += 1
    user.updated_at = now
    for other in session.scalars(select(PasswordResetToken).where(
        PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None)
    )):
        other.used_at = now
    log_audit(session, action="auth.password_reset_completed", actor_user_id=user.id,
              entity_type="user", entity_id=user.id)
    session.flush()


def review_patient_identity(session: Session, admin: User, patient_id: int, status: str, note: str) -> Patient:
    require_admin(admin)
    if status not in {"verified", "rejected"}:
        raise ValidationError("Choose verified or rejected.")
    patient = session.get(Patient, patient_id)
    if patient is None:
        raise ValidationError("Patient not found.")
    patient.identity_status = status
    patient.identity_reviewed_by = admin.id
    patient.identity_reviewed_at = datetime.utcnow()
    patient.identity_review_note = (note or "").strip() or None
    log_audit(session, action="admin.patient_identity_review", actor_user_id=admin.id,
              entity_type="patient", entity_id=patient.id,
              details={"status": status, "note": patient.identity_review_note})
    session.flush()
    return patient


def flag_possible_duplicate(session: Session, admin: User, patient_id: int, candidate_id: int, rationale: str) -> PatientDuplicateReview:
    require_admin(admin)
    if patient_id == candidate_id:
        raise ValidationError("Choose two different patient records.")
    if not (rationale or "").strip():
        raise ValidationError("Enter why these records may be duplicates.")
    if session.get(Patient, patient_id) is None or session.get(Patient, candidate_id) is None:
        raise ValidationError("Patient record not found.")
    low, high = sorted((patient_id, candidate_id))
    row = session.scalar(select(PatientDuplicateReview).where(
        PatientDuplicateReview.patient_id == low,
        PatientDuplicateReview.candidate_patient_id == high,
    ))
    if row:
        if row.status == "pending":
            raise ValidationError("These patient records are already under duplicate review.")
        row.status, row.rationale = "pending", rationale.strip()
        row.reviewed_by = None
        row.reviewed_at = None
    else:
        row = PatientDuplicateReview(patient_id=low, candidate_patient_id=high,
                                     rationale=rationale.strip(), status="pending")
        session.add(row)
    session.flush()
    log_audit(session, action="admin.patient_duplicate_flagged", actor_user_id=admin.id,
              entity_type="patient_duplicate_review", entity_id=row.id,
              details={"patient_ids": [low, high]})
    return row


def resolve_duplicate_review(session: Session, admin: User, review_id: int, confirmed_duplicate: bool, note: str) -> PatientDuplicateReview:
    require_admin(admin)
    row = session.get(PatientDuplicateReview, review_id)
    if row is None or row.status != "pending":
        raise ValidationError("Pending duplicate review not found.")
    row.status = "confirmed_duplicate" if confirmed_duplicate else "dismissed_different"
    row.reviewed_by, row.reviewed_at = admin.id, datetime.utcnow()
    if note.strip():
        row.rationale = f"{row.rationale}\nReview: {note.strip()}"
    log_audit(session, action="admin.patient_duplicate_reviewed", actor_user_id=admin.id,
              entity_type="patient_duplicate_review", entity_id=row.id,
              details={"status": row.status})
    session.flush()
    return row
