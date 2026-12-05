from __future__ import annotations

from datetime import datetime

import pytest

from hms.errors import PermissionDenied, ValidationError
from hms.models import CorrectionStatus, Notification, ObservationSource, ReviewStatus
from hms.services.access import grant_observation_access, request_relationship, resolve_relationship
from hms.services.health import (
    current_version, list_pending_critical_alerts, record_digital_acknowledgement,
    record_observation, request_correction, review_correction, review_observation,
)


def _link(ctx):
    session = ctx["session"]
    req = request_relationship(session, ctx["patient_user"], doctor_id=ctx["doctor"].id)
    resolve_relationship(session, ctx["doctor_user"], req.id, True)


def test_measurement_validation(ctx):
    session = ctx["session"]
    user = ctx["patient_user"]
    pid = ctx["patient"].id
    with pytest.raises(ValidationError):
        record_observation(
            session, user, patient_id=pid, type_code="height", measurement_at=datetime.utcnow(), value_numeric=10
        )
    obs = record_observation(
        session, user, patient_id=pid, type_code="blood_pressure", measurement_at=datetime.utcnow(),
        payload={"systolic": 120, "diastolic": 80},
    )
    ver = current_version(session, ctx["patient_user"], obs.id)
    assert ver.payload["systolic"] == 120
    assert obs.review_status == ReviewStatus.SUBMITTED
    assert obs.source == ObservationSource.PATIENT


def test_correction_preserves_original(ctx):
    session = ctx["session"]
    _link(ctx)
    obs = record_observation(
        session, ctx["patient_user"], patient_id=ctx["patient"].id, type_code="weight",
        measurement_at=datetime.utcnow(), value_numeric=70,
    )
    original = current_version(session, ctx["patient_user"], obs.id)
    req = request_correction(session, ctx["patient_user"], obs.id, reason="typo", proposed_numeric=72)
    assert original.value_numeric == 70
    from hms.services.access import grant_observation_access
    grant_observation_access(session, ctx["patient_user"], doctor_id=ctx["doctor"].id,
                             observation_id=obs.id, duration="7 days")
    review_correction(session, ctx["doctor_user"], req.id, True)
    latest = current_version(session, ctx["patient_user"], obs.id)
    assert latest.value_numeric == 72
    assert latest.version_no == 2
    assert original.id != latest.id
    assert req.status == CorrectionStatus.ACCEPTED
    assert obs.review_status == ReviewStatus.CLINICALLY_REVIEWED


def test_critical_alert_and_acknowledgement_require_observation_access(ctx):
    from sqlalchemy import select

    _link(ctx)
    session = ctx["session"]
    obs = record_observation(
        session, ctx["patient_user"], patient_id=ctx["patient"].id, type_code="glucose",
        measurement_at=datetime.utcnow(), value_numeric=401, unit="mg/dL", payload={"kind": "random"},
    )
    assert obs.is_critical
    assert list_pending_critical_alerts(session, ctx["doctor_user"]) == []
    assert session.scalar(select(Notification).where(Notification.recipient_user_id == ctx["doctor_user"].id)) is None
    with pytest.raises(PermissionDenied):
        current_version(session, ctx["doctor_user"], obs.id)
    with pytest.raises(PermissionDenied):
        record_digital_acknowledgement(session, ctx["doctor_user"], entity_type="observation", entity_id=obs.id)
    grant_observation_access(session, ctx["patient_user"], doctor_id=ctx["doctor"].id,
                             observation_id=obs.id, duration="24 hours")
    assert len(list_pending_critical_alerts(session, ctx["doctor_user"])) == 1
    assert current_version(session, ctx["doctor_user"], obs.id) is not None
    record_digital_acknowledgement(session, ctx["doctor_user"], entity_type="observation", entity_id=obs.id)


def test_patient_cannot_see_as_verified_before_review(ctx):
    session = ctx["session"]
    obs = record_observation(
        session, ctx["patient_user"], patient_id=ctx["patient"].id, type_code="temperature",
        measurement_at=datetime.utcnow(), value_numeric=36.8,
    )
    assert obs.review_status != ReviewStatus.CLINICALLY_REVIEWED


def test_isolation(ctx):
    session = ctx["session"]
    other = __import__("hms.services.auth", fromlist=["register_patient"]).register_patient(
        session, email="other@test.local", password="PatientPass123!", full_name="Other"
    )
    other_user = session.get(type(ctx["patient_user"]), other.user_id)
    with pytest.raises(PermissionDenied):
        record_observation(
            session, other_user, patient_id=ctx["patient"].id, type_code="weight",
            measurement_at=datetime.utcnow(), value_numeric=80,
        )
