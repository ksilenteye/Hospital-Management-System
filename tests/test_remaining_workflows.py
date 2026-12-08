from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select

from hms.errors import PermissionDenied, ValidationError
from hms.models import (
    Admission, AdmissionHistory, Appointment, DoctorPatientAccess, DoctorWorkplace,
    DiagnosticBooking, DiagnosticResult, DoctorSchedule, DoctorScheduleException,
    FacilityRoom, MedicalReport, User,
)
from hms.services import appointments as appointments_svc
from hms.services import directory as directory_svc
from hms.services import operations as ops
from hms.services import scribe as scribe_svc
from hms.services import sensitivity as sensitivity_svc
from hms.services import clinical as clinical_svc
from hms.services.auth import register_patient


def _encounter(session, ctx, status="in_progress"):
    row = Appointment(patient_id=ctx["patient"].id, doctor_id=ctx["doctor"].id,
        starts_at=datetime.utcnow() + timedelta(days=2), appointment_type="general_checkup", status=status)
    session.add(row)
    session.flush()
    return row


def _relationship(session, ctx):
    row = DoctorPatientAccess(doctor_id=ctx["doctor"].id, patient_id=ctx["patient"].id, active=True)
    session.add(row)
    session.flush()
    return row


def test_calendar_schedule_templates_date_overrides_and_patient_slot_duration(session, ctx):
    workplace = DoctorWorkplace(doctor_id=ctx["doctor"].id, facility_id=ctx["hospital"].id)
    session.add(workplace)
    session.flush()
    monday = date.today() + timedelta(days=(7 - date.today().weekday()) % 7 or 7)
    directory_svc.replace_weekly_schedules(
        session, ctx["admin"], workplace.id, [0, 2], 9 * 60, 17 * 60, 20
    )
    weekly = directory_svc.schedule_windows_for_date(session, ctx["doctor"].id, workplace.id, monday)
    assert len(weekly) == 1 and weekly[0].slot_duration_minutes == 20

    directory_svc.set_schedule_exception(
        session, ctx["admin"], workplace.id, monday,
        available=True, start_minute=10 * 60, end_minute=12 * 60,
        slot_duration_minutes=15, note="one-off shorter clinic",
    )
    exception = session.query(DoctorScheduleException).one()
    assert exception.is_available and exception.note == "one-off shorter clinic"
    assert directory_svc.schedule_windows_for_date(session, ctx["doctor"].id, workplace.id, monday)[0].slot_duration_minutes == 15

    starts = datetime.combine(monday, datetime.min.time()).replace(hour=10, minute=15)
    appointment = appointments_svc.book_appointment(
        session, ctx["patient_user"], ctx["doctor"].id, starts, "general_checkup"
    )
    assert appointment.ends_at == starts + timedelta(minutes=15)
    with pytest.raises(ValidationError, match="outside the doctor's published schedule"):
        appointments_svc.book_appointment(
            session, ctx["patient_user"], ctx["doctor"].id, starts + timedelta(minutes=5), "general_checkup"
        )
    with pytest.raises(ValidationError, match="already has a booking"):
        directory_svc.set_schedule_exception(
            session, ctx["admin"], workplace.id, monday, available=False, note="absence"
        )

    closed_date = monday + timedelta(days=1)
    directory_svc.set_schedule_exception(
        session, ctx["admin"], workplace.id, closed_date, available=False, note="not working"
    )
    assert directory_svc.schedule_windows_for_date(session, ctx["doctor"].id, workplace.id, closed_date) == []


def test_room_conflict_leave_and_role_scoped_calendar(session, ctx):
    doctor2 = ctx["doctor2"]
    wp1 = DoctorWorkplace(doctor_id=ctx["doctor"].id, facility_id=ctx["hospital"].id)
    wp2 = DoctorWorkplace(doctor_id=doctor2.id, facility_id=ctx["hospital"].id)
    session.add_all([wp1, wp2])
    session.flush()
    room = ops.add_room(session, ctx["admin"], ctx["hospital"].id, "Room A")
    starts = datetime.utcnow() + timedelta(days=3)
    a1 = Appointment(patient_id=ctx["patient"].id, doctor_id=ctx["doctor"].id,
                     starts_at=starts, appointment_type="demo", status="booked")
    a2 = Appointment(patient_id=ctx["patient"].id, doctor_id=doctor2.id,
                     starts_at=starts, appointment_type="demo", status="booked")
    session.add_all([a1, a2])
    session.flush()
    ops.assign_appointment_room(session, ctx["admin"], a1.id, room.id)
    with pytest.raises(ValidationError, match="already allocated"):
        ops.assign_appointment_room(session, ctx["admin"], a2.id, room.id)
    assert [row.id for row in ops.calendar_appointments(session, ctx["doctor_user"], starts.replace(hour=0, minute=0), starts.replace(hour=0, minute=0)+timedelta(days=1))] == [a1.id]
    with pytest.raises(PermissionDenied):
        ops.calendar_appointments(session, ctx["patient_user"], starts.replace(hour=0, minute=0), starts.replace(hour=0, minute=0)+timedelta(days=1))
    with pytest.raises(ValidationError, match="Resolve existing appointments"):
        ops.set_doctor_leave(session, ctx["admin"], ctx["doctor"].id, starts, starts+timedelta(hours=2))


def test_admission_bed_transfer_discharge_and_role_restrictions(session, ctx):
    ward = ops.add_ward(session, ctx["admin"], ctx["hospital"].id, "Synthetic Ward")
    bed1 = ops.add_bed(session, ctx["admin"], ward.id, "A-1")
    bed2 = ops.add_bed(session, ctx["admin"], ward.id, "A-2")
    admission = ops.admit_patient(session, ctx["admin"], ctx["patient"].id, bed1.id,
                                  "Synthetic admission", ctx["doctor"].id)
    assert admission.status == "admitted"
    with pytest.raises(ValidationError, match="already admitted"):
        ops.admit_patient(session, ctx["admin"], ctx["patient"].id, bed2.id, "duplicate", ctx["doctor"].id)
    ops.transfer_bed(session, ctx["admin"], admission.id, bed2.id, "Synthetic move")
    assert admission.bed_id == bed2.id
    ops.discharge_patient(session, ctx["admin"], admission.id, "Synthetic discharge summary")
    assert admission.status == "discharged"
    assert session.query(AdmissionHistory).filter_by(admission_id=admission.id).count() == 3
    assert ops.patient_admissions(session, ctx["patient_user"], ctx["patient"].id) == [admission]
    with pytest.raises(PermissionDenied):
        ops.patient_admissions(session, ctx["admin"], ctx["patient"].id)


def test_diagnostic_referral_slot_capacity_result_verification_release(session, ctx):
    _relationship(session, ctx)
    service = ops.create_diagnostic_service(session, ctx["admin"], "CBC", "Synthetic blood panel", "laboratory", True)
    referral = ops.issue_diagnostic_referral(session, ctx["doctor_user"], ctx["patient"].id, service.id, "Synthetic reason")
    slot = ops.create_diagnostic_slot(session, ctx["admin"], service.id, datetime.utcnow()+timedelta(days=2), capacity=1)
    with pytest.raises(ValidationError, match="referral"):
        ops.book_diagnostic(session, ctx["patient_user"], slot.id)
    booking = ops.book_diagnostic(session, ctx["patient_user"], slot.id, referral.id)
    assert slot.reserved_count == 1
    other_patient = register_patient(session, email="other.patient@test.local",
        password="OtherPatient123!", full_name="Other Synthetic Patient", phone="5552222")
    _relationship(session, {"doctor": ctx["doctor"], "patient": other_patient})
    other_referral = ops.issue_diagnostic_referral(session, ctx["doctor_user"], other_patient.id,
        service.id, "Synthetic capacity check")
    with pytest.raises(ValidationError, match="full"):
        ops.book_diagnostic(session, session.get(User, other_patient.user_id), slot.id, other_referral.id)
    from hms.services import diagnostics
    diagnostics.update_booking_status(session, ctx["admin"], booking.id, "checked_in")
    diagnostics.update_booking_status(session, ctx["admin"], booking.id, "in_progress")
    diagnostics.update_booking_status(session, ctx["admin"], booking.id, "completed")
    result = ops.submit_diagnostic_result(session, ctx["admin"], booking.id, "Synthetic lab result")
    assert result.status == "pending_verification"
    from hms.services import diagnostics
    assert diagnostics.patient_results(session, ctx["patient_user"])[0][2] == result
    with pytest.raises(PermissionDenied):
        ops.verify_diagnostic_result(session, ctx["doctor2_user"], result.id)
    diagnostics.grant_result_access(session, ctx["patient_user"], ctx["doctor"].id, result.id, "7 days")
    ops.verify_diagnostic_result(session, ctx["doctor_user"], result.id)
    ops.release_diagnostic_result(session, ctx["doctor_user"], result.id)
    assert ops.released_diagnostic_results(session, ctx["patient_user"]) == [result]


def test_diagnostic_result_versions_and_ai_access_revocation(session, ctx, monkeypatch):
    from hms.models import AIModelRegistry, AIPrediction, DiagnosticResultVersion
    from hms.services import diagnostic_ai, diagnostics

    relation = _relationship(session, ctx)
    service = ops.create_diagnostic_service(session, ctx["admin"], "DIAB", "Diabetes blood panel", "laboratory")
    slot = ops.create_diagnostic_slot(session, ctx["admin"], service.id, datetime.utcnow()+timedelta(days=2))
    booking = ops.book_diagnostic(session, ctx["patient_user"], slot.id)
    diagnostics.update_booking_status(session, ctx["admin"], booking.id, "checked_in")
    diagnostics.update_booking_status(session, ctx["admin"], booking.id, "in_progress")
    diagnostics.update_booking_status(session, ctx["admin"], booking.id, "completed")
    features = {
        "age": 45, "gender": "Female", "bmi": 26.5, "HbA1c_level": 6.1,
        "blood_glucose_level": 112, "hypertension": 0, "heart_disease": 0,
        "smoking_history": "non-smoker",
    }
    result = diagnostics.save_result(
        session, ctx["settings"], ctx["admin"], booking.id, test_date=datetime.utcnow().date(),
        result_text="Synthetic panel", readings={
            "hba1c": {"value": 6.1, "unit": "%"},
            "blood_glucose": {"value": 112, "unit": "mg/dL"},
            "diabetes_features": features,
        },
    )
    diagnostics.save_result(
        session, ctx["settings"], ctx["admin"], booking.id, test_date=datetime.utcnow().date(),
        result_text="Corrected synthetic panel",
        readings={
            "hba1c": {"value": 6.2, "unit": "%"},
            "blood_glucose": {"value": 114, "unit": "mg/dL"},
            "diabetes_features": {**features, "HbA1c_level": 6.2, "blood_glucose_level": 114},
        },
        edit_note="Synthetic correction",
    )
    versions = list(session.scalars(select(DiagnosticResultVersion).where(
        DiagnosticResultVersion.result_id == result.id).order_by(DiagnosticResultVersion.version_number)))
    assert [row.version_number for row in versions] == [1, 2]
    assert versions[0].result_text == "Synthetic panel"

    model = session.scalar(select(AIModelRegistry).where(AIModelRegistry.model_key == "diabetes_random_forest"))
    model.active = True
    model.version = "synthetic-test-model"
    monkeypatch.setattr(diagnostic_ai, "compatible_models", lambda *_args: [model])
    with pytest.raises(PermissionDenied, match="permission"):
        diagnostic_ai.run_analysis(session, ctx["settings"], ctx["doctor_user"], result.id, model.model_key,
            predictor=lambda *_args, **_kwargs: {})
    grant = diagnostics.grant_result_access(session, ctx["patient_user"], ctx["doctor"].id, result.id, "Until revoked")
    assert grant.expires_at is None
    from io import BytesIO
    from PIL import Image
    png = BytesIO()
    Image.new("RGB", (8, 8), (40, 80, 120)).save(png, format="PNG")

    def predictor(_model, **_kwargs):
        return {
            "predicted_class": "0", "score": 0.8, "class_scores": {"0": 0.8, "1": 0.2},
            "feature_contributions": {"HbA1c_level": 0.4},
            "explanation_metadata": {"method": "synthetic test"},
            "model_output_metadata": {"synthetic": True},
            "heatmap_png": png.getvalue(),
        }

    analysis, prediction = diagnostic_ai.run_analysis(
        session, ctx["settings"], ctx["doctor_user"], result.id, model.model_key, predictor=predictor)
    assert analysis.status == "completed"
    assert analysis.input_metadata["model_version"] == "synthetic-test-model"
    assert prediction.predicted_class == "0"
    assert diagnostic_ai.read_prediction_heatmap(
        session, ctx["settings"], ctx["doctor_user"], analysis.id,
    ).startswith(b"\x89PNG")
    review = diagnostic_ai.save_doctor_review(
        session, ctx["doctor_user"], analysis.id, review_status="Reviewed", agreement="uncertain",
        interpretation="Synthetic review", clinical_assessment="Synthetic assessment",
    )
    assert review.id is not None
    patient_view = diagnostic_ai.patient_visible_assessments(session, ctx["patient_user"])
    assert [(item.id, row.id) for item, row in patient_view] == [(review.id, result.id)]
    model.version = "later-registry-version"
    assert diagnostic_ai.doctor_analysis_history(session, ctx["doctor_user"])[0][0].input_metadata["model_version"] == "synthetic-test-model"
    assert session.query(AIPrediction).filter_by(analysis_id=analysis.id).count() == 1
    diagnostics.revoke_result_access(session, ctx["patient_user"], grant.id)
    assert diagnostic_ai.doctor_analysis_history(session, ctx["doctor_user"]) == []
    with pytest.raises(PermissionDenied):
        diagnostic_ai.read_prediction_heatmap(session, ctx["settings"], ctx["doctor_user"], analysis.id)
    with pytest.raises(PermissionDenied):
        diagnostic_ai.run_analysis(session, ctx["settings"], ctx["doctor_user"], result.id, model.model_key,
            predictor=predictor)


def test_diabetes_model_input_schema_rejects_missing_or_unsupported_values():
    from hms.ml.inference import validate_diabetes_features
    with pytest.raises(ValidationError, match="missing"):
        validate_diabetes_features({"age": 40})
    values = {
        "age": 40, "gender": "Other", "bmi": 25.0, "HbA1c_level": 5.8,
        "blood_glucose_level": 99, "hypertension": 0, "heart_disease": 0,
        "smoking_history": "non-smoker",
    }
    cleaned = validate_diabetes_features(values)
    assert cleaned["gender"] == "Other"
    assert cleaned["smoking_history"] == "never"
    values["gender"] = "Unknown"
    with pytest.raises(ValidationError, match="Female, Male, or Other"):
        validate_diabetes_features(values)


def test_privacy_request_approval_revokes_grants_but_direct_controls_remain(session, ctx):
    _relationship(session, ctx)
    report = MedicalReport(report_code="RPT-SYNTH", patient_id=ctx["patient"].id,
        uploader_user_id=ctx["patient_user"].id, original_filename="synthetic.pdf", stored_path="/tmp/synthetic",
        mime_type="application/pdf", file_size=1, file_hash="0"*64, report_type="other",
        processing_status="pending", clinical_review_status="submitted")
    session.add(report)
    session.flush()
    from hms.services.access import grant_report_access
    grant = grant_report_access(session, ctx["patient_user"], doctor_id=ctx["doctor"].id,
                                report_id=report.id, duration="7 days")
    request = ops.submit_privacy_request(session, ctx["patient_user"], "revoke_record_grants",
                                          "Synthetic revoke request", ctx["doctor"].id)
    ops.review_privacy_request(session, ctx["admin"], request.id, True, "Synthetic review")
    assert grant.active is False
    assert request.status == "reviewed"


def test_restricted_record_access_is_scoped_purpose_limited_and_revocable(session, ctx):
    _relationship(session, ctx)
    encounter = _encounter(session, ctx)
    report = clinical_svc.save_report_draft(session, ctx["doctor_user"], encounter.id,
        {"presenting_complaints":"x", "assessment":"x", "treatment_follow_up_plan":"x"})
    sensitivity_svc.set_sensitivity(session, ctx["patient_user"], "clinical_report", report.id, "highly_restricted")
    assert clinical_svc.reports_for_appointment(session, ctx["doctor_user"], encounter.id) == []
    access = sensitivity_svc.grant_restricted_record_access(session, ctx["patient_user"], ctx["doctor"].id,
        "clinical_report", report.id, "treatment", "24 hours")
    assert clinical_svc.reports_for_appointment(session, ctx["doctor_user"], encounter.id) == [report]
    sensitivity_svc.revoke_restricted_access(session, ctx["patient_user"], access.id)
    assert clinical_svc.reports_for_appointment(session, ctx["doctor_user"], encounter.id) == []


def test_restricted_record_purpose_is_enforced(session, ctx):
    _relationship(session, ctx)
    encounter = _encounter(session, ctx)
    report = clinical_svc.save_report_draft(session, ctx["doctor_user"], encounter.id,
        {"presenting_complaints":"x", "assessment":"x", "treatment_follow_up_plan":"x"})
    sensitivity_svc.set_sensitivity(session, ctx["patient_user"], "clinical_report", report.id, "restricted")
    sensitivity_svc.grant_restricted_record_access(session, ctx["patient_user"], ctx["doctor"].id,
        "clinical_report", report.id, "other", "24 hours")
    assert clinical_svc.reports_for_appointment(session, ctx["doctor_user"], encounter.id) == []
    sensitivity_svc.grant_restricted_record_access(session, ctx["patient_user"], ctx["doctor"].id,
        "clinical_report", report.id, "follow_up", "24 hours")
    assert clinical_svc.reports_for_appointment(session, ctx["doctor_user"], encounter.id) == [report]


def test_patient_sees_only_effective_replacement_prescription(session, ctx):
    from hms.models import Prescription

    encounter = _encounter(session, ctx, status="completed")
    original = Prescription(patient_id=ctx["patient"].id, doctor_id=ctx["doctor"].id,
        appointment_id=encounter.id, status="finalized", latest_version=1,
        finalized_at=datetime.utcnow())
    session.add(original)
    session.flush()
    replacement = Prescription(patient_id=ctx["patient"].id, doctor_id=ctx["doctor"].id,
        appointment_id=encounter.id, amendment_of_id=original.id, status="finalized",
        latest_version=1, finalized_at=datetime.utcnow())
    session.add(replacement)
    session.flush()
    _reports, active_orders = clinical_svc.patient_finalized_documents(
        session, ctx["patient_user"], ctx["patient"].id)
    assert active_orders == [replacement]


def test_scribe_requires_consent_stops_before_review_and_never_auto_approves(session, ctx):
    encounter = _encounter(session, ctx)
    with pytest.raises(PermissionDenied, match="consent"):
        scribe_svc.start_mock_session(session, ctx["doctor_user"], encounter.id)
    consent = scribe_svc.record_consent(session, ctx["doctor_user"], encounter.id, True)
    row = scribe_svc.start_mock_session(session, ctx["doctor_user"], encounter.id)
    assert row.state == "recording"
    transcript = "Symptoms: synthetic cough\nDuration: two days\nAllergies: none stated"
    scribe_svc.stop_mock_session(session, ctx["doctor_user"], row.id, transcript)
    assert row.state == "review_pending" and row.approved_items is None
    with pytest.raises(PermissionDenied):
        scribe_svc.approve_mock_items(session, ctx["doctor2_user"], row.id, ["symptoms"])
    scribe_svc.approve_mock_items(session, ctx["doctor_user"], row.id, ["symptoms"])
    assert row.approved_items == {"symptoms": "synthetic cough"}
    assert consent.consented and row.transcript == transcript


def test_latest_scribe_denial_overrides_older_consent(session, ctx):
    encounter = _encounter(session, ctx)
    scribe_svc.record_consent(session, ctx["doctor_user"], encounter.id, True)
    scribe_svc.record_consent(session, ctx["doctor_user"], encounter.id, False)
    with pytest.raises(PermissionDenied, match="consent"):
        scribe_svc.start_mock_session(session, ctx["doctor_user"], encounter.id)
