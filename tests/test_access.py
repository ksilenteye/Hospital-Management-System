from __future__ import annotations

from datetime import datetime

import pytest
from sqlalchemy import select

from hms.errors import PermissionDenied
from hms.models import GrantType, ReviewStatus
from hms.services.access import (
    can_view_patient_profile,
    can_view_observation,
    can_view_report,
    can_view_relationship_identifier,
    grant_report_access,
    request_relationship,
    resolve_relationship,
    revoke_relationship,
)
from hms.services.reports import upload_report


def _link(ctx):
    session = ctx["session"]
    req = request_relationship(session, ctx["patient_user"], doctor_id=ctx["doctor"].id)
    resolve_relationship(session, ctx["doctor_user"], req.id, True)


def _pdf(text: str = "Hemoglobin 13.5 g/dL") -> bytes:
    import fitz

    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def test_report_level_and_category_and_future_private(ctx):
    from hms.services.reports import list_patient_reports

    session, settings = ctx["session"], ctx["settings"]
    _link(ctx)
    r1 = upload_report(
        session, ctx["patient_user"], settings, patient_id=ctx["patient"].id,
        filename="lab1.pdf", data=_pdf("Glucose 95 mg/dL"), report_type="laboratory",
    )
    grant_report_access(session, ctx["patient_user"], doctor_id=ctx["doctor"].id, category="laboratory", duration="Until revoked")
    assert list_patient_reports(session, ctx["doctor_user"], ctx["patient"].id) == [r1]
    r2 = upload_report(
        session, ctx["patient_user"], settings, patient_id=ctx["patient"].id,
        filename="lab2.pdf", data=_pdf("Glucose 100 mg/dL"), report_type="laboratory",
    )
    assert can_view_report(session, ctx["doctor_user"], r1)
    assert not can_view_report(session, ctx["doctor_user"], r2)
    grant_report_access(session, ctx["patient_user"], doctor_id=ctx["doctor"].id, report_id=r2.id, duration="7 days")
    assert can_view_report(session, ctx["doctor_user"], r2)


def test_individual_revoke_does_not_end_relationship_and_hides_report(ctx):
    from hms.services.access import revoke_grant
    from hms.services.reports import list_patient_reports, read_report_bytes
    from hms.models import DoctorPatientAccess

    _link(ctx)
    report = upload_report(ctx["session"], ctx["patient_user"], ctx["settings"], patient_id=ctx["patient"].id,
                           filename="revoke.pdf", data=_pdf(), report_type="other")
    grant = grant_report_access(ctx["session"], ctx["patient_user"], doctor_id=ctx["doctor"].id,
                                report_id=report.id, duration="7 days")
    revoke_grant(ctx["session"], ctx["patient_user"], grant.id)
    assert ctx["session"].scalar(select(DoctorPatientAccess).where(
        DoctorPatientAccess.doctor_id == ctx["doctor"].id, DoctorPatientAccess.patient_id == ctx["patient"].id,
        DoctorPatientAccess.active.is_(True),
    )) is not None
    assert list_patient_reports(ctx["session"], ctx["doctor_user"], ctx["patient"].id) == []
    with pytest.raises(PermissionDenied):
        read_report_bytes(ctx["session"], ctx["doctor_user"], report.id)


def test_relationship_revokes_grants_and_uploaders_have_no_implicit_access(ctx):
    from hms.services.access import grant_clinical_entry_access, grant_observation_access
    from hms.services.health import add_clinical_entry, record_observation

    session, settings = ctx["session"], ctx["settings"]
    _link(ctx)
    patient_report = upload_report(
        session, ctx["patient_user"], settings, patient_id=ctx["patient"].id,
        filename="p.pdf", data=_pdf("Height 170 cm"), report_type="other",
        share_with_doctor_ids=[ctx["doctor"].id], share_duration="24 hours",
    )
    doctor_report = upload_report(
        session, ctx["doctor_user"], settings, patient_id=ctx["patient"].id,
        filename="d.pdf", data=_pdf("Weight 70 kg"), report_type="other",
    )
    observation = record_observation(session, ctx["patient_user"], patient_id=ctx["patient"].id,
                                     type_code="weight", measurement_at=datetime.utcnow(), value_numeric=70, unit="kg")
    entry = add_clinical_entry(session, ctx["patient_user"], ctx["patient"].id, "condition", {"description": "Example"})
    observation_grant = grant_observation_access(session, ctx["patient_user"], doctor_id=ctx["doctor"].id,
                                                 observation_id=observation.id, duration="30 days")
    history_grant = grant_clinical_entry_access(session, ctx["patient_user"], doctor_id=ctx["doctor"].id,
                                                entry_id=entry.id, duration="30 days")
    from hms.models import DiagnosticBooking, DiagnosticResult, DiagnosticResultAccessGrant, DiagnosticService, DiagnosticSlot
    service = DiagnosticService(code="TEST-LAB", name="Test laboratory", service_type="laboratory",
                               created_by_user_id=ctx["admin"].id)
    session.add(service)
    session.flush()
    slot = DiagnosticSlot(service_id=service.id, starts_at=datetime.utcnow(), capacity=1)
    session.add(slot)
    session.flush()
    booking = DiagnosticBooking(patient_id=ctx["patient"].id, service_id=service.id,
                                slot_id=slot.id, starts_at=slot.starts_at)
    session.add(booking)
    session.flush()
    result = DiagnosticResult(booking_id=booking.id, entered_by_user_id=ctx["admin"].id)
    session.add(result)
    session.flush()
    diagnostic_grant = DiagnosticResultAccessGrant(patient_id=ctx["patient"].id,
        doctor_id=ctx["doctor"].id, result_id=result.id, granted_by_user_id=ctx["patient_user"].id)
    session.add(diagnostic_grant)
    session.flush()
    assert not can_view_patient_profile(session, ctx["doctor_user"], ctx["patient"].id)
    assert can_view_relationship_identifier(session, ctx["doctor_user"], ctx["patient"].id)
    assert can_view_report(session, ctx["doctor_user"], patient_report)
    assert not can_view_report(session, ctx["doctor_user"], doctor_report)
    revoke_relationship(session, ctx["patient_user"], ctx["doctor"].id, ctx["patient"].id)
    assert not can_view_patient_profile(session, ctx["doctor_user"], ctx["patient"].id)
    assert not can_view_relationship_identifier(session, ctx["doctor_user"], ctx["patient"].id)
    assert not can_view_report(session, ctx["doctor_user"], patient_report)
    assert not can_view_report(session, ctx["doctor_user"], doctor_report)
    assert not can_view_observation(session, ctx["doctor_user"], observation)
    assert observation_grant.active is False and history_grant.active is False
    assert diagnostic_grant.revoked_at is not None
    _link(ctx)
    assert not can_view_report(session, ctx["doctor_user"], patient_report)
    assert not can_view_observation(session, ctx["doctor_user"], observation)


def test_other_doctor_no_automatic_access(ctx):
    session, settings = ctx["session"], ctx["settings"]
    _link(ctx)
    report = upload_report(
        session, ctx["patient_user"], settings, patient_id=ctx["patient"].id,
        filename="p.pdf", data=_pdf("Glucose 90 mg/dL"), report_type="laboratory",
        share_with_doctor_ids=[ctx["doctor"].id], share_duration="30 days",
    )
    assert not can_view_report(session, ctx["doctor2_user"], report)
    assert not can_view_patient_profile(session, ctx["doctor2_user"], ctx["patient"].id)


def test_report_duration_is_explicit_and_expiry_uses_injected_clock(ctx):
    from datetime import timedelta, timezone
    from hms.errors import ValidationError

    session, settings = ctx["session"], ctx["settings"]
    _link(ctx)
    report = upload_report(session, ctx["patient_user"], settings, patient_id=ctx["patient"].id,
                          filename="fixed.pdf", data=_pdf(), report_type="other")
    start = datetime(2026, 10, 27, 1, 7)
    grant = grant_report_access(session, ctx["patient_user"], doctor_id=ctx["doctor"].id,
                                report_id=report.id, duration="24 hours", now=start)
    assert grant.expires_at == start + timedelta(hours=24)
    assert can_view_report(session, ctx["doctor_user"], report, now=start)
    assert not can_view_report(session, ctx["doctor_user"], report, now=grant.expires_at)
    assert grant.active is False
    with pytest.raises(ValidationError):
        grant_report_access(session, ctx["patient_user"], doctor_id=ctx["doctor"].id,
                            report_id=report.id, duration="forever-ish", now=start)
    with pytest.raises(ValidationError):
        grant_report_access(session, ctx["patient_user"], doctor_id=ctx["doctor"].id,
                            report_id=report.id, duration="24 hours", now=datetime.now(timezone.utc))


def test_relationship_alone_does_not_show_observations_or_history(ctx):
    from hms.services.health import add_clinical_entry, latest_entries, list_observations, record_observation

    _link(ctx)
    session = ctx["session"]
    obs = record_observation(session, ctx["patient_user"], patient_id=ctx["patient"].id,
                             type_code="weight", measurement_at=datetime.utcnow(), value_numeric=68, unit="kg")
    entry = add_clinical_entry(session, ctx["patient_user"], ctx["patient"].id, "allergy",
                               {"description": "Example", "notes": "patient-entered"})
    assert not can_view_observation(session, ctx["doctor_user"], obs)
    assert list_observations(session, ctx["doctor_user"], ctx["patient"].id) == []
    assert latest_entries(session, ctx["doctor_user"], ctx["patient"].id, "allergy") == []
    from hms.services.access import grant_observation_access, grant_clinical_entry_access, revoke_record_grant
    obs_grant = grant_observation_access(session, ctx["patient_user"], doctor_id=ctx["doctor"].id,
                                         observation_id=obs.id, duration="7 days")
    history_grant = grant_clinical_entry_access(session, ctx["patient_user"], doctor_id=ctx["doctor"].id,
                                                entry_id=entry.id, duration="7 days")
    assert can_view_observation(session, ctx["doctor_user"], obs)
    assert list_observations(session, ctx["doctor_user"], ctx["patient"].id) == [obs]
    assert latest_entries(session, ctx["doctor_user"], ctx["patient"].id, "allergy") == [entry]
    revoke_record_grant(session, ctx["patient_user"], grant_kind="observation", grant_id=obs_grant.id)
    revoke_record_grant(session, ctx["patient_user"], grant_kind="history", grant_id=history_grant.id)
    assert not can_view_observation(session, ctx["doctor_user"], obs)
    assert latest_entries(session, ctx["doctor_user"], ctx["patient"].id, "allergy") == []


def test_upload_time_sharing_requires_duration_and_is_scoped(ctx):
    from hms.errors import ValidationError

    _link(ctx)
    with pytest.raises(ValidationError):
        upload_report(ctx["session"], ctx["patient_user"], ctx["settings"], patient_id=ctx["patient"].id,
                      filename="missing-duration.pdf", data=_pdf(), report_type="other",
                      share_with_doctor_ids=[ctx["doctor"].id])


def test_observation_grant_rejects_another_patients_record(ctx):
    from hms.errors import ValidationError
    from hms.services.auth import register_patient
    from hms.services.health import record_observation

    _link(ctx)
    other = register_patient(ctx["session"], email="other@test.local", password="OtherPass123!",
                             full_name="Other Patient", phone="5552222")
    other_user = ctx["session"].get(type(ctx["patient_user"]), other.user_id)
    other_obs = record_observation(ctx["session"], other_user, patient_id=other.id, type_code="weight",
                                   measurement_at=datetime.utcnow(), value_numeric=55, unit="kg")
    from hms.services.access import grant_observation_access
    with pytest.raises(ValidationError):
        grant_observation_access(ctx["session"], ctx["patient_user"], doctor_id=ctx["doctor"].id,
                                 observation_id=other_obs.id, duration="24 hours")
