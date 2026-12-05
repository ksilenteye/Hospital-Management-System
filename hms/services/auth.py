from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from hms.audit import log_audit
from hms.codes import unique_code
from hms.errors import HMSError, PermissionDenied, ValidationError
from hms.models import (
    AccountStatus,
    ApprovalStatus,
    Doctor,
    Patient,
    PatientLegalProxy,
    Role,
    User,
)
from hms.security import hash_password, validate_password_strength, verify_password


def _normalize_email(email: str) -> str:
    email = (email or "").strip().lower()
    if "@" not in email or "." not in email.split("@")[-1]:
        raise ValidationError("Enter a valid email address.")
    return email


def get_user(session: Session, user_id: int) -> User | None:
    return session.get(User, user_id)


def require_user(session: Session, user_id: int | None) -> User:
    if not user_id:
        raise PermissionDenied("Authentication required.")
    user = get_user(session, user_id)
    if user is None:
        raise PermissionDenied("Session is invalid.")
    return user


def require_roles(user: User, *roles: Role) -> User:
    if user.role not in roles:
        raise PermissionDenied("You do not have permission for this action.")
    if user.account_status == AccountStatus.SUSPENDED:
        raise PermissionDenied("Account is suspended.")
    return user


def require_admin(user: User) -> User:
    require_roles(user, Role.ADMIN)
    if user.account_status != AccountStatus.ACTIVE:
        raise PermissionDenied("Admin account is not active.")
    return user


def require_approved_doctor(session: Session, user: User) -> Doctor:
    require_roles(user, Role.DOCTOR)
    doctor = session.scalar(select(Doctor).where(Doctor.user_id == user.id))
    if doctor is None:
        raise PermissionDenied("Doctor profile is missing.")
    if doctor.approval_status != ApprovalStatus.APPROVED or user.account_status != AccountStatus.ACTIVE:
        raise PermissionDenied("Doctor account is not approved.")
    return doctor


def require_patient(session: Session, user: User) -> Patient:
    require_roles(user, Role.PATIENT)
    if user.account_status != AccountStatus.ACTIVE:
        raise PermissionDenied("Patient account is not active.")
    patient = session.scalar(select(Patient).where(Patient.user_id == user.id))
    if patient is None:
        raise PermissionDenied("Patient profile is missing.")
    return patient


def _ensure_unique_email(session: Session, email: str) -> None:
    existing = session.scalar(select(User).where(User.email == email))
    if existing:
        raise ValidationError("An account with this email already exists.")


def register_patient(
    session: Session,
    *,
    email: str,
    password: str,
    full_name: str,
    phone: str | None = None,
) -> Patient:
    email = _normalize_email(email)
    full_name = (full_name or "").strip()
    if not full_name:
        raise ValidationError("Full name is required.")
    err = validate_password_strength(password)
    if err:
        raise ValidationError(err)
    _ensure_unique_email(session, email)
    user = User(
        email=email,
        password_hash=hash_password(password),
        role=Role.PATIENT,
        account_status=AccountStatus.ACTIVE,
    )
    session.add(user)
    session.flush()
    patient = Patient(
        user_id=user.id,
        patient_code=unique_code(session, Patient, "patient_code", "PAT"),
        full_name=full_name,
        phone=phone,
    )
    session.add(patient)
    session.flush()
    log_audit(session, action="patient.register", actor_user_id=user.id, entity_type="patient", entity_id=patient.id)
    return patient


def register_doctor(
    session: Session,
    *,
    email: str,
    password: str,
    full_name: str,
    license_number: str,
    qualification: str | None = None,
    phone: str | None = None,
) -> Doctor:
    email = _normalize_email(email)
    full_name = (full_name or "").strip()
    license_number = (license_number or "").strip()
    if not full_name or not license_number:
        raise ValidationError("Full name and license number are required.")
    err = validate_password_strength(password)
    if err:
        raise ValidationError(err)
    _ensure_unique_email(session, email)
    user = User(
        email=email,
        password_hash=hash_password(password),
        role=Role.DOCTOR,
        account_status=AccountStatus.PENDING,
    )
    session.add(user)
    session.flush()
    doctor = Doctor(
        user_id=user.id,
        doctor_code=unique_code(session, Doctor, "doctor_code", "DOC"),
        full_name=full_name,
        license_number=license_number,
        qualification=qualification,
        phone=phone,
        approval_status=ApprovalStatus.PENDING,
    )
    session.add(doctor)
    session.flush()
    log_audit(session, action="doctor.register", actor_user_id=user.id, entity_type="doctor", entity_id=doctor.id)
    return doctor


def bootstrap_admin(session: Session, email: str, password: str) -> User:
    email = _normalize_email(email)
    err = validate_password_strength(password)
    if err:
        raise ValidationError(err)
    existing_admin = session.scalar(select(User).where(User.role == Role.ADMIN))
    if existing_admin:
        raise HMSError("An administrator already exists. Bootstrap is disabled.")
    _ensure_unique_email(session, email)
    user = User(
        email=email,
        password_hash=hash_password(password),
        role=Role.ADMIN,
        account_status=AccountStatus.ACTIVE,
    )
    session.add(user)
    session.flush()
    log_audit(session, action="admin.bootstrap", actor_user_id=user.id, entity_type="user", entity_id=user.id)
    return user


def authenticate(session: Session, email: str, password: str) -> User:
    email = _normalize_email(email)
    user = session.scalar(select(User).where(User.email == email))
    if user is None or not verify_password(user.password_hash, password):
        raise PermissionDenied("Invalid email or password.")
    if user.account_status == AccountStatus.SUSPENDED:
        raise PermissionDenied("Account is suspended.")
    if user.account_status == AccountStatus.REJECTED:
        raise PermissionDenied("Account was rejected.")
    user.last_login_at = datetime.utcnow()
    log_audit(session, action="auth.login", actor_user_id=user.id, entity_type="user", entity_id=user.id)
    session.flush()
    return user


def set_account_status(session: Session, admin: User, user_id: int, status: AccountStatus) -> User:
    require_admin(admin)
    target = session.get(User, user_id)
    if target is None:
        raise ValidationError("User not found.")
    if target.role == Role.ADMIN and target.id != admin.id:
        raise PermissionDenied("Cannot change another administrator this way.")
    target.account_status = status
    target.session_version += 1
    target.updated_at = datetime.utcnow()
    log_audit(
        session,
        action="admin.account_status",
        actor_user_id=admin.id,
        entity_type="user",
        entity_id=target.id,
        details={"status": status.value},
    )
    session.flush()
    return target


def review_doctor(session: Session, admin: User, doctor_id: int, approve: bool, reason: str | None = None) -> Doctor:
    require_admin(admin)
    doctor = session.get(Doctor, doctor_id)
    if doctor is None:
        raise ValidationError("Doctor not found.")
    doctor.approval_status = ApprovalStatus.APPROVED if approve else ApprovalStatus.REJECTED
    doctor.reviewed_by = admin.id
    doctor.reviewed_at = datetime.utcnow()
    user = session.get(User, doctor.user_id)
    if user:
        user.account_status = AccountStatus.ACTIVE if approve else AccountStatus.REJECTED
        user.session_version += 1
    log_audit(
        session,
        action="admin.doctor_review",
        actor_user_id=admin.id,
        entity_type="doctor",
        entity_id=doctor.id,
        details={"approved": approve, "reason": reason},
    )
    session.flush()
    return doctor


def admin_count(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(User).where(User.role == Role.ADMIN)) or 0
