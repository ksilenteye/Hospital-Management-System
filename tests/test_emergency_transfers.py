from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from hms.errors import PermissionDenied, ValidationError
from hms.models import ObservationSource, RequestStatus, TransferStatus, Urgency
from hms.services.access import (
    can_view_patient_profile,
    can_view_report,
    can_view_observation,
    consent_transfer,
    create_transfer,
    request_emergency_access,
    request_relationship,
    resolve_relationship,
    resolve_transfer,
    revoke_relationship,
    revoke_transfer,
    review_emergency_request,
    set_transfer_authorization,
)
from hms.services.reports import upload_report
from hms.services.health import record_observation


def _pdf() -> bytes:
    import fitz

    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Glucose 95 mg/dL")
    data = doc.tobytes()
    doc.close()
    return data


def _link(ctx):
    session = ctx["session"]
    req = request_relationship(session, ctx["patient_user"], doctor_id=ctx["doctor"].id)
    resolve_relationship(session, ctx["doctor_user"], req.id, True)


def test_emergency_requires_admin_and_enforces_expiry(ctx):
    session = ctx["session"]
    req = request_emergency_access(
        session, ctx["doctor_user"], patient_id=ctx["patient"].id, reason="unconscious",
        urgency=Urgency.CRITICAL, clinical_context="ER", requested_scope={"profile": True, "all_reports": True},
    )
    assert req.status == RequestStatus.PENDING
    assert not can_view_patient_profile(session, ctx["doctor_user"], ctx["patient"].id)
    with pytest.raises(ValidationError, match="1 to 24 hours"):
        review_emergency_request(session, ctx["admin"], req.id, approve=True, hours=25)
    review_emergency_request(session, ctx["admin"], req.id, approve=True, hours=1)
    assert can_view_patient_profile(session, ctx["doctor_user"], ctx["patient"].id)
    from hms.models import EmergencyAccessGrant

    grant = session.query(EmergencyAccessGrant).one()
    grant.expires_at = datetime.utcnow() - timedelta(minutes=1)
    session.flush()
    assert not can_view_patient_profile(session, ctx["doctor_user"], ctx["patient"].id)


def test_unauthorized_emergency_checkbox_is_not_enough(ctx):
    session = ctx["session"]
    assert not can_view_patient_profile(session, ctx["doctor_user"], ctx["patient"].id)


def test_transfer_item_auth_and_no_full_record(ctx):
    session, settings = ctx["session"], ctx["settings"]
    _link(ctx)
    report = upload_report(
        session, ctx["patient_user"], settings, patient_id=ctx["patient"].id,
        filename="p.pdf", data=_pdf(), report_type="laboratory",
        share_with_doctor_ids=[ctx["doctor"].id], share_duration="7 days",
    )
    private = upload_report(
        session, ctx["patient_user"], settings, patient_id=ctx["patient"].id,
        filename="priv.pdf", data=_pdf(), report_type="imaging",
    )
    with pytest.raises(PermissionDenied):
        create_transfer(
            session, ctx["doctor_user"], patient_id=ctx["patient"].id, receiving_doctor_id=ctx["doctor2"].id,
            reason="referral", items=[("report", private.id)],
        )
    set_transfer_authorization(session, ctx["patient_user"], ctx["doctor"].id, True)
    transfer = create_transfer(
        session, ctx["doctor_user"], patient_id=ctx["patient"].id, receiving_doctor_id=ctx["doctor2"].id,
        reason="referral", items=[("report", report.id)],
    )
    assert transfer.status == TransferStatus.PENDING_RECIPIENT
    resolve_transfer(session, ctx["doctor2_user"], transfer.id, True)
    assert can_view_report(session, ctx["doctor2_user"], report)
    assert not can_view_report(session, ctx["doctor2_user"], private)
    assert not can_view_patient_profile(session, ctx["doctor2_user"], ctx["patient"].id)
    recipient_relationship = request_relationship(session, ctx["patient_user"], doctor_id=ctx["doctor2"].id)
    resolve_relationship(session, ctx["doctor2_user"], recipient_relationship.id, True)
    revoke_relationship(session, ctx["patient_user"], ctx["doctor2"].id, ctx["patient"].id)
    assert can_view_report(session, ctx["doctor2_user"], report)


def test_transfer_requires_consent_without_standing_auth(ctx):
    session, settings = ctx["session"], ctx["settings"]
    _link(ctx)
    report = upload_report(
        session, ctx["patient_user"], settings, patient_id=ctx["patient"].id,
        filename="p.pdf", data=_pdf(), report_type="laboratory",
        share_with_doctor_ids=[ctx["doctor"].id], share_duration="7 days",
    )
    transfer = create_transfer(
        session, ctx["doctor_user"], patient_id=ctx["patient"].id, receiving_doctor_id=ctx["doctor2"].id,
        reason="consult", items=[("report", report.id)],
    )
    assert transfer.status == TransferStatus.AWAITING_CONSENT
    with pytest.raises(PermissionDenied):
        resolve_transfer(session, ctx["doctor2_user"], transfer.id, True)
    consent_transfer(session, ctx["patient_user"], transfer.id, True)
    resolve_transfer(session, ctx["doctor2_user"], transfer.id, True)
    assert transfer.status == TransferStatus.COMPLETED


def test_emergency_profile_and_report_scope_are_independent(ctx):
    from hms.models import EmergencyAccessGrant
    from hms.services.access import disclose_emergency_report

    session, settings = ctx["session"], ctx["settings"]
    report = upload_report(session, ctx["patient_user"], settings, patient_id=ctx["patient"].id,
                          filename="scope.pdf", data=_pdf(), report_type="laboratory")
    unrelated = upload_report(session, ctx["patient_user"], settings, patient_id=ctx["patient"].id,
                              filename="out-of-scope.pdf", data=_pdf(), report_type="imaging")
    req = request_emergency_access(session, ctx["doctor_user"], patient_id=ctx["patient"].id,
        reason="urgent review", urgency=Urgency.HIGH, clinical_context=None,
        requested_scope={"report_ids": [report.id]})
    review_emergency_request(session, ctx["admin"], req.id, approve=True)
    grant = session.query(EmergencyAccessGrant).one()
    assert not can_view_patient_profile(session, ctx["doctor_user"], ctx["patient"].id)
    assert can_view_report(session, ctx["doctor_user"], report)
    grant.expires_at = datetime.utcnow() - timedelta(seconds=1)
    session.flush()
    assert not can_view_report(session, ctx["doctor_user"], report)
    grant.expires_at = datetime.utcnow() + timedelta(hours=1)
    session.flush()
    assert not can_view_report(session, ctx["doctor_user"], unrelated)
    with pytest.raises(PermissionDenied):
        disclose_emergency_report(session, ctx["admin"], grant.id, unrelated.id)
    with pytest.raises(ValidationError):
        disclose_emergency_report(session, ctx["admin"], grant.id, report.id + 100)
    with pytest.raises(ValidationError):
        request_emergency_access(session, ctx["doctor_user"], patient_id=ctx["patient"].id,
            reason="bad scope", urgency=Urgency.HIGH, clinical_context=None,
            requested_scope={"all_reports": "yes"})


def test_emergency_approval_cannot_expand_scope_or_share_with_other_doctor(ctx):
    from hms.services.access import review_emergency_request

    session = ctx["session"]
    req = request_emergency_access(session, ctx["doctor_user"], patient_id=ctx["patient"].id,
        reason="urgent", urgency=Urgency.CRITICAL, clinical_context=None,
        requested_scope={"profile": True})
    with pytest.raises(PermissionDenied):
        review_emergency_request(session, ctx["admin"], req.id, approve=True, approved_scope={"all_reports": True})
    review_emergency_request(session, ctx["admin"], req.id, approve=True)
    assert not can_view_patient_profile(session, ctx["doctor2_user"], ctx["patient"].id)


def test_emergency_all_observations_request_can_be_narrowed_by_admin(ctx):
    session = ctx["session"]
    first = record_observation(session, ctx["patient_user"], patient_id=ctx["patient"].id,
        type_code="weight", measurement_at=datetime.utcnow(), value_numeric=65, unit="kg")
    second = record_observation(session, ctx["patient_user"], patient_id=ctx["patient"].id,
        type_code="weight", measurement_at=datetime.utcnow(), value_numeric=66, unit="kg")
    req = request_emergency_access(session, ctx["doctor_user"], patient_id=ctx["patient"].id,
        reason="urgent observation review", urgency=Urgency.HIGH, clinical_context=None,
        requested_scope={"all_observations": True})
    review_emergency_request(session, ctx["admin"], req.id, approve=True,
        approved_scope={"observation_ids": [first.id]})
    assert can_view_observation(session, ctx["doctor_user"], first)
    assert not can_view_observation(session, ctx["doctor_user"], second)


def test_transfer_grants_only_selected_observation(ctx):
    from hms.services.health import list_observations
    from datetime import datetime

    _link(ctx)
    observation = record_observation(ctx["session"], ctx["doctor_user"], patient_id=ctx["patient"].id,
        type_code="weight", measurement_at=datetime.utcnow(), value_numeric=70, unit="kg", source=ObservationSource.DOCTOR)
    from hms.services.access import grant_observation_access
    grant_observation_access(ctx["session"], ctx["patient_user"], doctor_id=ctx["doctor"].id,
                            observation_id=observation.id, duration="7 days")
    transfer = create_transfer(ctx["session"], ctx["doctor_user"], patient_id=ctx["patient"].id,
        receiving_doctor_id=ctx["doctor2"].id, reason="consult", items=[("observation", observation.id)])
    consent_transfer(ctx["session"], ctx["patient_user"], transfer.id, True)
    resolve_transfer(ctx["session"], ctx["doctor2_user"], transfer.id, True)
    assert observation in list_observations(ctx["session"], ctx["doctor2_user"], ctx["patient"].id)
    unrelated = record_observation(ctx["session"], ctx["patient_user"], patient_id=ctx["patient"].id,
        type_code="weight", measurement_at=datetime.utcnow(), value_numeric=71, unit="kg")
    assert unrelated not in list_observations(ctx["session"], ctx["doctor2_user"], ctx["patient"].id)
    revoke_transfer(ctx["session"], ctx["patient_user"], transfer.id)
    with pytest.raises(PermissionDenied):
        list_observations(ctx["session"], ctx["doctor2_user"], ctx["patient"].id)
