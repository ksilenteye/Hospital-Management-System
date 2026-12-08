from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from hms.errors import PermissionDenied, ValidationError
from hms.models import (
    AccountStatus, Doctor, PatientDuplicateReview, PasswordResetToken,
    Specialization, StaffInvitation, User,
)
from hms.services.accounts import (
    accept_doctor_invitation, change_password, create_doctor_invitation,
    doctor_invitation_details, flag_possible_duplicate, issue_password_reset, reset_password,
    resolve_duplicate_review, review_patient_identity,
)
from hms.services.auth import authenticate, require_roles
from hms.security import verify_password


def test_doctor_invitation_is_hashed_single_use_and_keeps_admin_approval(session, ctx):
    admin = ctx["admin"]
    spec = session.scalar(select(Specialization).where(Specialization.code == "cardiology"))
    invitation, raw = create_doctor_invitation(
        session, admin, email="invite@hospital.test", full_name="Invited Doctor",
        license_number="LIC-77", department="Cardiology", specialization_ids=[spec.id],
    )
    assert raw not in invitation.token_hash
    assert invitation.token_hash != raw
    assert doctor_invitation_details(session, raw) == {
        "full_name": "Invited Doctor", "email": "invite@hospital.test"
    }
    doctor = accept_doctor_invitation(session, raw, "NewDoctor123")
    assert doctor.department == "Cardiology"
    assert doctor.approval_status.value == "pending"
    assert doctor.specializations[0].specialization_id == spec.id
    assert invitation.used_at is not None
    with pytest.raises(ValidationError):
        accept_doctor_invitation(session, raw, "NewDoctor123")


def test_invitation_expiration_is_enforced(session, ctx):
    invitation, raw = create_doctor_invitation(
        session, ctx["admin"], email="expired@hospital.test", full_name="Expired Doctor",
        license_number="LIC-78",
    )
    invitation.expires_at = datetime.utcnow() - timedelta(seconds=1)
    with pytest.raises(ValidationError, match="expired"):
        accept_doctor_invitation(session, raw, "NewDoctor123")


def test_invitation_and_identity_operations_require_admin(session, ctx):
    with pytest.raises(PermissionDenied):
        create_doctor_invitation(
            session, ctx["doctor_user"], email="x@hospital.test", full_name="X", license_number="L-1"
        )
    with pytest.raises(PermissionDenied):
        review_patient_identity(session, ctx["doctor_user"], ctx["patient"].id, "verified", "")


def test_password_change_and_reset_are_single_use_and_invalidate_sessions(session, ctx):
    user = ctx["patient_user"]
    old_version = user.session_version
    change_password(session, user.id, "PatientPass123!", "PatientNext123!")
    assert user.session_version == old_version + 1
    assert verify_password(user.password_hash, "PatientNext123!")
    with pytest.raises(PermissionDenied):
        authenticate(session, user.email, "PatientPass123!")
    raw = issue_password_reset(session, user.email)
    assert raw
    row = session.scalar(select(PasswordResetToken).where(PasswordResetToken.user_id == user.id))
    assert row.token_hash != raw
    prior_version = user.session_version
    reset_password(session, raw, "PatientReset123!")
    assert user.session_version == prior_version + 1
    assert authenticate(session, user.email, "PatientReset123!").id == user.id
    with pytest.raises(ValidationError, match="already used"):
        reset_password(session, raw, "PatientAgain123!")


def test_unknown_reset_request_is_generic_and_creates_no_token(session):
    assert issue_password_reset(session, "unknown@hospital.test") is None
    assert list(session.scalars(select(PasswordResetToken))) == []


def test_password_reset_expiration_and_strength_validation(session, ctx):
    raw = issue_password_reset(session, ctx["patient_user"].email)
    row = session.scalar(select(PasswordResetToken).where(PasswordResetToken.user_id == ctx["patient_user"].id))
    row.expires_at = datetime.utcnow() - timedelta(seconds=1)
    with pytest.raises(ValidationError, match="expired"):
        reset_password(session, raw, "ChangedPass123")
    raw = issue_password_reset(session, ctx["patient_user"].email)
    with pytest.raises(ValidationError, match="8 characters"):
        reset_password(session, raw, "short")


def test_patient_identity_review_and_duplicate_review_are_audited(session, ctx):
    admin, patient = ctx["admin"], ctx["patient"]
    other = __import__("hms.services.auth", fromlist=["register_patient"]).register_patient(
        session, email="second-patient@test.local", password="PatientTwo123!", full_name="Second Patient"
    )
    assert patient.identity_status == "pending"
    review_patient_identity(session, admin, patient.id, "verified", "Government ID checked in person")
    assert patient.identity_status == "verified"
    assert patient.identity_reviewed_by == admin.id
    review = flag_possible_duplicate(session, admin, patient.id, other.id, "Same reported date of birth")
    assert review.patient_id < review.candidate_patient_id
    assert review.status == "pending"
    resolve_duplicate_review(session, admin, review.id, False, "Different people after manual review")
    assert review.status == "dismissed_different"
    with pytest.raises(ValidationError):
        resolve_duplicate_review(session, admin, review.id, True, "second resolution")


def test_inactive_account_cannot_use_role_services_but_pending_doctor_can_sign_in(session, ctx):
    from hms.models import Role

    doctor_user = ctx["doctor_user"]
    doctor_user.account_status = AccountStatus.PENDING
    assert authenticate(session, doctor_user.email, "DoctorPass123!").id == doctor_user.id
    with pytest.raises(PermissionDenied, match="not active"):
        require_roles(doctor_user, Role.DOCTOR)


def test_local_token_display_is_disabled_outside_dev_and_test(monkeypatch):
    from hms.config import load_settings

    monkeypatch.setenv("HMS_LOCAL_TOKEN_DISPLAY", "true")
    monkeypatch.setenv("HMS_ENVIRONMENT", "production")
    assert not load_settings().local_token_display
    monkeypatch.setenv("HMS_ENVIRONMENT", "development")
    assert load_settings().local_token_display
