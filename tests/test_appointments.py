from datetime import date, datetime, time, timedelta

import pytest

from hms.errors import ValidationError
from hms.models import User
from hms.services.appointments import book_appointment, list_appointments, update_appointment
from hms.services.directory import add_schedule, affiliate_doctor
from hms.services.nursing import create_nurse


def test_booking_rechecks_capacity_and_runs_queue(ctx):
    session = ctx["session"]
    workplace = affiliate_doctor(session, user=ctx["admin"], doctor_id=ctx["doctor"].id,
                                 facility_id=ctx["hospital"].id, as_admin=True)
    visit_day = date.today() + timedelta(days=7)
    add_schedule(session, ctx["doctor_user"], workplace.id, visit_day.weekday(), 600, 720)
    starts_at = datetime.combine(visit_day, time(10, 0))
    booked = book_appointment(session, ctx["patient_user"], ctx["doctor"].id, starts_at, "general_checkup")
    with pytest.raises(ValidationError):
        book_appointment(session, ctx["patient_user"], ctx["doctor"].id, starts_at, "general_checkup")
    nurse = create_nurse(session, ctx["admin"], "queue.nurse@test.local", "Queue Nurse", "NursePass123!")
    nurse_user = session.get(User, nurse.user_id)
    update_appointment(session, nurse_user, booked.id, "arrived")
    update_appointment(session, nurse_user, booked.id, "ready")
    update_appointment(session, ctx["doctor_user"], booked.id, "in_progress")
    update_appointment(session, ctx["doctor_user"], booked.id, "completed")
    assert list_appointments(session, ctx["patient_user"])[0].status == "completed"


def test_patient_only_sees_their_appointments(ctx):
    session = ctx["session"]
    workplace = affiliate_doctor(session, user=ctx["admin"], doctor_id=ctx["doctor"].id,
                                 facility_id=ctx["hospital"].id, as_admin=True)
    visit_day = date.today() + timedelta(days=7)
    add_schedule(session, ctx["doctor_user"], workplace.id, visit_day.weekday(), 600, 720)
    book_appointment(session, ctx["patient_user"], ctx["doctor"].id,
                     datetime.combine(visit_day, time(10, 0)), "specialty")
    other = list_appointments(session, ctx["patient_user"])
    assert len(other) == 1
