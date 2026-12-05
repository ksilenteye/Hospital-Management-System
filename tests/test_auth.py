from __future__ import annotations

import pytest

from hms.errors import HMSError, PermissionDenied, ValidationError
from hms.models import AccountStatus, ApprovalStatus, Role, User
from hms.security import verify_password
from hms.services.auth import (
    authenticate,
    bootstrap_admin,
    register_doctor,
    register_patient,
    review_doctor,
)


def test_patient_registration_and_login(session):
    patient = register_patient(session, email="a@b.com", password="password1", full_name="A")
    assert patient.patient_code.startswith("PAT-")
    user = authenticate(session, "a@b.com", "password1")
    assert user.role == Role.PATIENT
    assert verify_password(user.password_hash, "password1")
    assert "password1" not in user.password_hash


def test_duplicate_email_rejected(session):
    register_patient(session, email="a@b.com", password="password1", full_name="A")
    with pytest.raises(ValidationError):
        register_patient(session, email="A@b.com", password="password1", full_name="B")


def test_admin_bootstrap_once_and_no_public_admin(session):
    admin = bootstrap_admin(session, "admin@x.com", "password1")
    assert admin.role == Role.ADMIN
    with pytest.raises(HMSError):
        bootstrap_admin(session, "admin2@x.com", "password1")
    # public registration helpers never take a role argument
    patient = register_patient(session, email="p@x.com", password="password1", full_name="P")
    assert session.get(User, patient.user_id).role == Role.PATIENT


def test_doctor_pending_until_approved(session):
    admin = bootstrap_admin(session, "admin@x.com", "password1")
    doctor = register_doctor(session, email="d@x.com", password="password1", full_name="D", license_number="L")
    user = authenticate(session, "d@x.com", "password1")
    assert user.account_status == AccountStatus.PENDING
    assert doctor.approval_status == ApprovalStatus.PENDING
    review_doctor(session, admin, doctor.id, True)
    session.refresh(user)
    session.refresh(doctor)
    assert user.account_status == AccountStatus.ACTIVE
    assert doctor.approval_status == ApprovalStatus.APPROVED


def test_invalid_login(session):
    register_patient(session, email="a@b.com", password="password1", full_name="A")
    with pytest.raises(PermissionDenied):
        authenticate(session, "a@b.com", "wrongpass")
