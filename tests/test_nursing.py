from datetime import datetime

import pytest

from hms.errors import PermissionDenied, ValidationError
from hms.models import ObservationSource, User
from hms.services.health import record_observation
from hms.services.nursing import assign_patient, create_nurse, create_task, update_task


def test_nurse_assignment_task_and_observation_scope(ctx):
    session = ctx["session"]
    nurse = create_nurse(session, ctx["admin"], "nurse@test.local", "Nora Nurse", "NursePass123!", "Ward A")
    assign_patient(session, ctx["admin"], nurse.user_id, ctx["patient"].id)
    task = create_task(session, ctx["admin"], nurse.user_id, ctx["patient"].id, "Check temperature", priority="high")
    nurse_user = session.get(User, nurse.user_id)
    update_task(session, nurse_user, task.id, "completed", "Recorded at bedside")
    session.refresh(task)
    assert task.status == "completed"
    with pytest.raises(ValidationError, match="valid status"):
        update_task(session, nurse_user, task.id, "in_progress")
    observation = record_observation(
        session, nurse_user, patient_id=ctx["patient"].id, type_code="spo2", measurement_at=datetime.utcnow(),
        value_numeric=98, unit="%", source=ObservationSource.NURSE,
    )
    assert observation.author_user_id == nurse.user_id


def test_nurse_cannot_update_another_nurses_task(ctx):
    session = ctx["session"]
    nurse_a = create_nurse(session, ctx["admin"], "nurse.a@test.local", "Nora A", "NursePass123!")
    nurse_b = create_nurse(session, ctx["admin"], "nurse.b@test.local", "Nora B", "NursePass123!")
    assign_patient(session, ctx["admin"], nurse_a.user_id, ctx["patient"].id)
    task = create_task(session, ctx["admin"], nurse_a.user_id, ctx["patient"].id, "Check pulse")
    with pytest.raises(PermissionDenied):
        update_task(session, session.get(User, nurse_b.user_id), task.id, "completed", "Done")
