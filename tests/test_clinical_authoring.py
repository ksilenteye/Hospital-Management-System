from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from hms.errors import PermissionDenied, ValidationError
from hms.models import (
    Appointment, ClinicalReport, ClinicalReportVersion, MedicationCatalogueItem,
    Prescription, PrescriptionVersion,
)
from hms.services.clinical import (
    active_medications, add_medication_catalogue_item, finalize_clinical_report,
    finalize_prescription, patient_finalized_documents, prescription_latest_version,
    report_latest_version, reports_for_appointment, save_prescription_draft,
    save_report_draft,
)


def _encounter(session, ctx, *, doctor_id=None):
    doctor = doctor_id or ctx["doctor"].id
    appointment = Appointment(
        patient_id=ctx["patient"].id, doctor_id=doctor,
        starts_at=datetime.utcnow() + timedelta(days=1), appointment_type="general_checkup",
        status="in_progress", reason="synthetic test encounter",
    )
    session.add(appointment)
    session.flush()
    return appointment


def _report_values(**overrides):
    values = {
        "presenting_complaints": "Synthetic test complaint",
        "symptoms_duration": "Synthetic duration",
        "relevant_history": "Synthetic history",
        "examination_findings": "Synthetic examination",
        "assessment": "Synthetic provisional assessment",
        "treatment_follow_up_plan": "Synthetic follow-up plan",
    }
    values.update(overrides)
    return values


def test_clinical_report_draft_version_finalize_and_amendment(session, ctx):
    appointment = _encounter(session, ctx)
    report = save_report_draft(session, ctx["doctor_user"], appointment.id, _report_values())
    save_report_draft(session, ctx["doctor_user"], appointment.id,
                      _report_values(symptoms_duration="Updated synthetic duration"), report_id=report.id)
    assert report.status == "draft"
    assert report.latest_version == 2
    finalize_clinical_report(session, ctx["doctor_user"], report.id,
                             _report_values(symptoms_duration="Final synthetic duration"))
    assert report.status == "finalized"
    assert report.latest_version == 3
    assert report_latest_version(session, report).state == "finalized"
    old_versions = list(session.scalars(select(ClinicalReportVersion).where(
        ClinicalReportVersion.report_id == report.id
    ).order_by(ClinicalReportVersion.version_number)))
    assert [v.version_number for v in old_versions] == [1, 2, 3]
    with pytest.raises(ValidationError, match="immutable"):
        save_report_draft(session, ctx["doctor_user"], appointment.id, _report_values(), report_id=report.id)
    amendment = save_report_draft(
        session, ctx["doctor_user"], appointment.id, _report_values(), amendment_of_id=report.id
    )
    assert amendment.amendment_of_id == report.id
    assert report.status == "finalized"
    assert len(list(session.scalars(select(ClinicalReportVersion).where(
        ClinicalReportVersion.report_id == report.id
    )))) == 3


def test_clinical_report_finalization_requires_core_sections(session, ctx):
    appointment = _encounter(session, ctx)
    report = save_report_draft(session, ctx["doctor_user"], appointment.id, {"presenting_complaints": "Only complaint"})
    with pytest.raises(ValidationError, match="assessment"):
        finalize_clinical_report(session, ctx["doctor_user"], report.id, {"presenting_complaints": "Only complaint"})
    assert report.status == "draft"


def test_only_encounter_doctor_can_author_clinical_report(session, ctx):
    appointment = _encounter(session, ctx)
    with pytest.raises(PermissionDenied):
        save_report_draft(session, ctx["doctor2_user"], appointment.id, _report_values())
    assert list(session.scalars(select(ClinicalReport))) == []


def test_patient_sees_only_finalized_reports_and_wrong_patient_is_denied(session, ctx):
    appointment = _encounter(session, ctx)
    report = save_report_draft(session, ctx["doctor_user"], appointment.id, _report_values())
    assert patient_finalized_documents(session, ctx["patient_user"], ctx["patient"].id) == ([], [])
    finalize_clinical_report(session, ctx["doctor_user"], report.id, _report_values())
    reports, prescriptions = patient_finalized_documents(session, ctx["patient_user"], ctx["patient"].id)
    assert [row.id for row in reports] == [report.id]
    assert prescriptions == []
    with pytest.raises(PermissionDenied):
        patient_finalized_documents(session, ctx["patient_user"], ctx["patient"].id + 1)


def test_prescription_catalogue_draft_finalize_history_and_amendment(session, ctx):
    med = add_medication_catalogue_item(
        session, ctx["admin"], name="Synthetic Catalogue Entry", composition="test-only",
        strength="demo strength", dosage_form="demo form",
    )
    assert active_medications(session) == [med]
    appointment = _encounter(session, ctx)
    items = [{"medication_id": med.id, "dose": "synthetic dose", "route": "oral",
              "frequency": "synthetic frequency", "duration": "synthetic duration",
              "instructions": "synthetic instruction"}]
    prescription = save_prescription_draft(session, ctx["doctor_user"], appointment.id, items)
    assert prescription.status == "draft"
    finalize_prescription(session, ctx["doctor_user"], prescription.id, items)
    assert prescription.status == "finalized"
    assert prescription_latest_version(session, prescription).state == "finalized"
    amendment = save_prescription_draft(
        session, ctx["doctor_user"], appointment.id, items, amendment_of_id=prescription.id
    )
    assert amendment.amendment_of_id == prescription.id
    reports, released_prescriptions = patient_finalized_documents(session, ctx["patient_user"], ctx["patient"].id)
    assert reports == []
    assert [row.id for row in released_prescriptions] == [prescription.id]
    assert len(list(session.scalars(select(PrescriptionVersion).where(
        PrescriptionVersion.prescription_id == prescription.id
    )))) == 2


def test_prescription_requires_admin_catalogue_and_complete_final_fields(session, ctx):
    appointment = _encounter(session, ctx)
    with pytest.raises(ValidationError, match="catalogue"):
        save_prescription_draft(session, ctx["doctor_user"], appointment.id,
                                [{"medication_id": 999, "dose": "x"}])
    med = add_medication_catalogue_item(
        session, ctx["admin"], name="Another Synthetic Entry", strength="demo", dosage_form="demo"
    )
    draft = save_prescription_draft(session, ctx["doctor_user"], appointment.id,
                                    [{"medication_id": med.id, "dose": "synthetic dose"}])
    with pytest.raises(ValidationError, match="route"):
        finalize_prescription(session, ctx["doctor_user"], draft.id,
                              [{"medication_id": med.id, "dose": "synthetic dose"}])


def test_only_encounter_doctor_can_author_prescription(session, ctx):
    med = add_medication_catalogue_item(
        session, ctx["admin"], name="Authorization Test Entry", strength="demo", dosage_form="demo"
    )
    appointment = _encounter(session, ctx)
    with pytest.raises(PermissionDenied):
        save_prescription_draft(session, ctx["doctor2_user"], appointment.id,
                                [{"medication_id": med.id, "dose": "dose"}])
    assert list(session.scalars(select(Prescription))) == []
