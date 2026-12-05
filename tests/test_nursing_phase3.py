from datetime import datetime, timedelta

import pytest

from hms.errors import PermissionDenied, ValidationError
from hms.models import Appointment, MedicationAdministration, NurseAssignment, NursingTask
from hms.services.clinical import add_medication_catalogue_item, finalize_prescription, save_prescription_draft
from hms.services.handovers import acknowledge_handover, create_handover, handovers_for_nurse
from hms.services.medication import list_prescriptions_for_assigned_patients, record_administration
from hms.services.notifications import list_notifications, notify_nurse_task_deadlines
from hms.services.nursing import (add_task_type, assign_patient, create_nurse, create_task,
                                  set_task_type_active)


def _nurse(session, admin, email):
    profile = create_nurse(session, admin, email, email.split("@")[0], "NursePass123!")
    return session.get(type(admin), profile.user_id)


def _assignment(session, ctx, email="nurse@test.local"):
    nurse = _nurse(session, ctx["admin"], email)
    assign_patient(session, ctx["admin"], nurse.id, ctx["patient"].id)
    return nurse


def test_configurable_task_type_due_and_deadline_notification_dedupe(session, ctx):
    nurse = _assignment(session, ctx)
    task_type = add_task_type(session, ctx["admin"], "observation", "Synthetic vital check")
    due = datetime(2026, 11, 30, 12, 0)
    task = create_task(session, ctx["admin"], nurse.id, ctx["patient"].id,
                       "Synthetic observation", "test only", "high", due,
                       category="observation", task_type_id=task_type.id)
    assert task.due_at == due
    assert task.nurse_user_id == nurse.id
    with pytest.raises(ValidationError, match="category"):
        create_task(session, ctx["admin"], nurse.id, ctx["patient"].id,
                    "Mismatch", category="medication", task_type_id=task_type.id)
    notify_nurse_task_deadlines(session, nurse, now=due)
    notify_nurse_task_deadlines(session, nurse, now=due)
    reminders = [n for n in list_notifications(session, nurse) if n.entity_id == task.id and "due" in n.title.lower()]
    assert len(reminders) == 1
    set_task_type_active(session, ctx["admin"], task_type.id, False)
    with pytest.raises(ValidationError, match="active task type"):
        create_task(session, ctx["admin"], nurse.id, ctx["patient"].id,
                    "Inactive type", category="observation", task_type_id=task_type.id)


def test_medication_record_requires_finalized_order_assigned_nurse_and_reason(session, ctx):
    nurse = _assignment(session, ctx)
    appointment = Appointment(patient_id=ctx["patient"].id, doctor_id=ctx["doctor"].id,
        starts_at=datetime.utcnow() + timedelta(days=1), appointment_type="general_checkup", status="in_progress")
    session.add(appointment)
    session.flush()
    catalogue = add_medication_catalogue_item(session, ctx["admin"], name="Synthetic med", strength="demo", dosage_form="demo")
    items = [{"medication_id": catalogue.id, "dose": "prescribed dose", "route": "oral",
              "frequency": "once", "duration": "one day"}]
    draft = save_prescription_draft(session, ctx["doctor_user"], appointment.id, items)
    with pytest.raises(ValidationError, match="finalized"):
        record_administration(session, nurse, prescription_id=draft.id, prescription_version_id=1,
            item_index=0, status="administered", actual_dose="dose", actual_route="oral", event_at=datetime.now())
    finalize_prescription(session, ctx["doctor_user"], draft.id, items)
    assert any(n.entity_type == "prescription" and n.entity_id == draft.id
               for n in list_notifications(session, nurse))
    prescriptions = list_prescriptions_for_assigned_patients(session, nurse)
    assert len(prescriptions) == 1
    prescription, version = prescriptions[0]
    with pytest.raises(ValidationError, match="reason"):
        record_administration(session, nurse, prescription_id=prescription.id, prescription_version_id=version.id,
            item_index=0, status="missed", actual_dose=None, actual_route=None, event_at=datetime.now())
    outsider = _nurse(session, ctx["admin"], "outsider@test.local")
    with pytest.raises(PermissionDenied, match="assigned"):
        record_administration(session, outsider, prescription_id=prescription.id, prescription_version_id=version.id,
            item_index=0, status="administered", actual_dose="dose", actual_route="oral", event_at=datetime.now())
    assert session.query(MedicationAdministration).count() == 0
    record_administration(session, nurse, prescription_id=prescription.id, prescription_version_id=version.id,
        item_index=0, status="administered", actual_dose="actual dose", actual_route="oral", event_at=datetime.now())
    assert session.query(MedicationAdministration).count() == 1


def test_handover_requires_both_assignments_and_incoming_acknowledges(session, ctx):
    outgoing = _assignment(session, ctx, "outgoing@test.local")
    incoming = _assignment(session, ctx, "incoming@test.local")
    row = create_handover(session, outgoing, patient_id=ctx["patient"].id,
        incoming_nurse_user_id=incoming.id, current_care_status="Synthetic stable status",
        outstanding_task_ids=[], follow_up_observation_ids=[], pending_medication_notes="Synthetic pending note")
    assert row.status == "pending"
    assert len(handovers_for_nurse(session, outgoing)) == 1
    with pytest.raises(PermissionDenied, match="incoming"):
        acknowledge_handover(session, outgoing, row.id)
    acknowledge_handover(session, incoming, row.id)
    assert row.status == "acknowledged"
    with pytest.raises(ValidationError, match="already been acknowledged"):
        acknowledge_handover(session, incoming, row.id)


def test_handover_rejects_nurse_not_assigned_to_patient(session, ctx):
    outgoing = _assignment(session, ctx, "outgoing2@test.local")
    incoming = _nurse(session, ctx["admin"], "unassigned@test.local")
    with pytest.raises(PermissionDenied, match="Both nurses"):
        create_handover(session, outgoing, patient_id=ctx["patient"].id,
            incoming_nurse_user_id=incoming.id, current_care_status="status",
            outstanding_task_ids=[], follow_up_observation_ids=[])
