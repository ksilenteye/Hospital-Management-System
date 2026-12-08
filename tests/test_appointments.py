from datetime import date, datetime, time, timedelta

import pytest

from hms.errors import PermissionDenied, ValidationError
from hms.models import Appointment, DoctorLeave, User
from hms.services.appointments import book_appointment, list_appointments, update_appointment
from hms.services.directory import add_schedule, affiliate_doctor
from hms.services.nursing import assign_nurse_to_doctor, create_nurse


def test_booking_rechecks_capacity_and_runs_queue(ctx):
    session = ctx["session"]
    workplace = affiliate_doctor(session, user=ctx["admin"], doctor_id=ctx["doctor"].id,
                                 facility_id=ctx["hospital"].id, as_admin=True)
    visit_day = date.today() + timedelta(days=7)
    add_schedule(session, ctx["admin"], workplace.id, visit_day.weekday(), 600, 720)
    starts_at = datetime.combine(visit_day, time(10, 0))
    booked = book_appointment(session, ctx["patient_user"], ctx["doctor"].id, starts_at, "general_checkup")
    with pytest.raises(ValidationError):
        book_appointment(session, ctx["patient_user"], ctx["doctor"].id, starts_at, "general_checkup")
    nurse = create_nurse(session, ctx["admin"], "queue.nurse@test.local", "Queue Nurse", "NursePass123!")
    nurse_user = session.get(User, nurse.user_id)
    assign_nurse_to_doctor(session, ctx["admin"], ctx["doctor"].id, nurse_user.id)
    update_appointment(session, nurse_user, booked.id, "arrived")
    update_appointment(session, nurse_user, booked.id, "ready")
    with pytest.raises(ValidationError, match="15-minute grace"):
        update_appointment(session, nurse_user, booked.id, "no_show")
    update_appointment(session, ctx["doctor_user"], booked.id, "in_progress")
    update_appointment(session, ctx["doctor_user"], booked.id, "completed")
    assert list_appointments(session, ctx["patient_user"])[0].status == "completed"


def test_patient_only_sees_their_appointments(ctx):
    session = ctx["session"]
    workplace = affiliate_doctor(session, user=ctx["admin"], doctor_id=ctx["doctor"].id,
                                 facility_id=ctx["hospital"].id, as_admin=True)
    visit_day = date.today() + timedelta(days=7)
    add_schedule(session, ctx["admin"], workplace.id, visit_day.weekday(), 600, 720)
    book_appointment(session, ctx["patient_user"], ctx["doctor"].id,
                     datetime.combine(visit_day, time(10, 0)), "specialty")
    other = list_appointments(session, ctx["patient_user"])
    assert len(other) == 1


def test_unassigned_nurse_cannot_access_doctor_queue(ctx):
    session = ctx["session"]
    workplace = affiliate_doctor(session, user=ctx["admin"], doctor_id=ctx["doctor"].id,
                                 facility_id=ctx["hospital"].id, as_admin=True)
    visit_day = date.today() + timedelta(days=7)
    add_schedule(session, ctx["admin"], workplace.id, visit_day.weekday(), 600, 720)
    booked = book_appointment(session, ctx["patient_user"], ctx["doctor"].id,
                              datetime.combine(visit_day, time(10, 0)), "general_checkup")
    nurse = create_nurse(session, ctx["admin"], "unassigned.nurse@test.local", "Unassigned Nurse", "NursePass123!")
    nurse_user = session.get(User, nurse.user_id)
    from hms.errors import PermissionDenied
    with pytest.raises(PermissionDenied, match="not assigned"):
        update_appointment(session, nurse_user, booked.id, "arrived")


def test_patient_cancellation_clears_leave_reschedule_marker(ctx):
    leave = DoctorLeave(doctor_id=ctx["doctor"].id,
        starts_at=datetime.utcnow() + timedelta(days=2),
        ends_at=datetime.utcnow() + timedelta(days=2, hours=2),
        created_by_user_id=ctx["admin"].id)
    ctx["session"].add(leave)
    ctx["session"].flush()
    row = Appointment(patient_id=ctx["patient"].id, doctor_id=ctx["doctor"].id,
        starts_at=datetime.utcnow() + timedelta(days=1), appointment_type="review",
        status="booked", needs_reschedule=True, absence_leave_id=leave.id)
    ctx["session"].add(row)
    ctx["session"].flush()
    update_appointment(ctx["session"], ctx["patient_user"], row.id, "cancelled")
    assert row.status == "cancelled"
    assert not row.needs_reschedule and row.absence_leave_id is None
