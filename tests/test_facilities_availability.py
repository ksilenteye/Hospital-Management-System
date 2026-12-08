from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from hms.errors import PermissionDenied, ValidationError
from hms.models import DoctorAttendance, DoctorAvailability, DoctorSchedule, FacilityStatus, FacilityType, RequestStatus
from hms.services.directory import (
    add_schedule,
    affiliate_doctor,
    availability_decision,
    check_in,
    create_facility,
    is_currently_available,
    request_facility,
    review_facility_request,
    set_manual_availability,
)


LOCAL = ZoneInfo("Asia/Kolkata")
TUESDAY_0107 = datetime(2026, 10, 27, 1, 7, tzinfo=LOCAL)


def _scheduled_doctor(ctx):
    session = ctx["session"]
    amrita = create_facility(session, ctx["admin"], name="amrita", facility_type=FacilityType.HOSPITAL)
    workplace = affiliate_doctor(session, user=ctx["doctor_user"], doctor_id=ctx["doctor"].id,
                                facility_id=amrita.id)
    schedule = add_schedule(session, ctx["admin"], workplace.id, 1, 64, 120)
    checkin_local = datetime(2026, 10, 27, 0, 55, tzinfo=LOCAL)
    session.add(DoctorAttendance(
        doctor_id=ctx["doctor"].id,
        workplace_id=workplace.id,
        check_in_at=checkin_local.astimezone(timezone.utc).replace(tzinfo=None),
    ))
    set_manual_availability(session, ctx["admin"], workplace.id, True)
    session.flush()
    return workplace, schedule


def test_admin_creates_facility(ctx):
    session = ctx["session"]
    fac = create_facility(session, ctx["admin"], name="Clinic A", facility_type=FacilityType.CLINIC)
    assert fac.status == FacilityStatus.ACTIVE
    assert fac.facility_code.startswith("FAC-")


def test_doctor_cannot_change_management_owned_schedule(ctx):
    workplace = affiliate_doctor(session=ctx["session"], user=ctx["admin"],
        doctor_id=ctx["doctor"].id, facility_id=ctx["hospital"].id, as_admin=True)
    with pytest.raises(PermissionDenied):
        add_schedule(ctx["session"], ctx["doctor_user"], workplace.id, 1, 9 * 60, 17 * 60)


def test_doctor_facility_request_requires_admin(ctx):
    session = ctx["session"]
    req = request_facility(session, ctx["doctor_user"], name="New Clinic", facility_type=FacilityType.CLINIC)
    assert req.status == RequestStatus.PENDING
    review_facility_request(session, ctx["admin"], req.id, True)
    assert req.status == RequestStatus.ACCEPTED
    assert req.created_facility_id is not None


def test_multiple_workplaces_and_availability_isolation(ctx):
    session = ctx["session"]
    from hms.models import FacilityType

    other = create_facility(session, ctx["admin"], name="Clinic B", facility_type=FacilityType.CLINIC)
    wp1 = affiliate_doctor(session, user=ctx["doctor_user"], doctor_id=ctx["doctor"].id, facility_id=ctx["hospital"].id)
    wp2 = affiliate_doctor(session, user=ctx["doctor_user"], doctor_id=ctx["doctor"].id, facility_id=other.id)
    add_schedule(session, ctx["admin"], wp1.id, 1, 0, 24 * 60)
    add_schedule(session, ctx["admin"], wp2.id, 2, 0, 24 * 60)
    check_in(session, ctx["doctor_user"], wp1.id)
    check_in(session, ctx["doctor_user"], wp2.id)
    set_manual_availability(session, ctx["admin"], wp1.id, True)
    set_manual_availability(session, ctx["admin"], wp2.id, True)
    assert availability_decision(session, ctx["doctor"].id, wp1.id, TUESDAY_0107).available
    assert not availability_decision(session, ctx["doctor"].id, wp2.id, TUESDAY_0107).available
    wednesday = TUESDAY_0107 + timedelta(days=1)
    assert availability_decision(session, ctx["doctor"].id, wp2.id, wednesday).available
    assert not availability_decision(session, ctx["doctor"].id, wp1.id, wednesday).available
    set_manual_availability(session, ctx["admin"], wp1.id, False)
    assert not availability_decision(session, ctx["doctor"].id, wp1.id, TUESDAY_0107).available
    assert availability_decision(session, ctx["doctor"].id, wp2.id, wednesday).available


def test_overlapping_doctor_workplace_schedules_are_rejected(ctx):
    session = ctx["session"]
    other = create_facility(session, ctx["admin"], name="Clinic C", facility_type=FacilityType.CLINIC)
    wp1 = affiliate_doctor(session, user=ctx["admin"], doctor_id=ctx["doctor"].id,
                           facility_id=ctx["hospital"].id, as_admin=True)
    wp2 = affiliate_doctor(session, user=ctx["admin"], doctor_id=ctx["doctor"].id,
                           facility_id=other.id, as_admin=True)
    add_schedule(session, ctx["admin"], wp1.id, 1, 9 * 60, 12 * 60)
    with pytest.raises(ValidationError, match="cannot overlap"):
        add_schedule(session, ctx["admin"], wp2.id, 1, 11 * 60, 14 * 60)


def test_tuesday_0107_is_available_from_selected_workplace_state(ctx):
    session = ctx["session"]
    workplace, schedule = _scheduled_doctor(ctx)
    assert workplace.facility.name == "amrita"
    assert schedule.doctor_id == ctx["doctor"].id
    assert schedule.workplace_id == workplace.id
    assert schedule.weekday == TUESDAY_0107.weekday() == 1
    saved = session.scalar(select(DoctorAvailability).where(
        DoctorAvailability.doctor_id == ctx["doctor"].id,
        DoctorAvailability.workplace_id == workplace.id,
    ))
    attendance = session.scalar(select(DoctorAttendance).where(
        DoctorAttendance.doctor_id == ctx["doctor"].id,
        DoctorAttendance.workplace_id == workplace.id,
    ))
    assert saved is not None and saved.is_available is True
    assert attendance is not None and attendance.check_out_at is None
    result = availability_decision(session, ctx["doctor"].id, workplace.id, TUESDAY_0107)
    assert result.available
    assert result.reasons == ("Available",)


@pytest.mark.parametrize(
    ("local_time", "available", "reason"),
    [
        ((1, 3), False, "Outside scheduled hours"),
        ((1, 4), True, "Available"),
        ((2, 0), False, "Outside scheduled hours"),
        ((2, 1), False, "Outside scheduled hours"),
    ],
)
def test_schedule_boundaries_are_start_inclusive_end_exclusive(ctx, local_time, available, reason):
    workplace, _ = _scheduled_doctor(ctx)
    now = datetime(2026, 10, 27, *local_time, tzinfo=LOCAL)
    result = availability_decision(ctx["session"], ctx["doctor"].id, workplace.id, now)
    assert result.available is available
    assert reason in result.reasons


def test_weekday_manual_attendance_and_status_reasons(ctx):
    session = ctx["session"]
    workplace, schedule = _scheduled_doctor(ctx)
    monday = datetime(2026, 10, 26, 1, 7, tzinfo=LOCAL)
    wrong_day = availability_decision(session, ctx["doctor"].id, workplace.id, monday)
    assert not wrong_day.available
    assert "No schedule for today" in wrong_day.reasons

    attendance = session.scalar(select(DoctorAttendance).where(
        DoctorAttendance.doctor_id == ctx["doctor"].id,
        DoctorAttendance.workplace_id == workplace.id,
    ))
    attendance.check_out_at = TUESDAY_0107.astimezone(timezone.utc).replace(tzinfo=None)
    no_checkin = availability_decision(session, ctx["doctor"].id, workplace.id, TUESDAY_0107)
    assert "Not checked in at this workplace" in no_checkin.reasons

    attendance.check_out_at = None
    set_manual_availability(session, ctx["admin"], workplace.id, False)
    manual_off = availability_decision(session, ctx["doctor"].id, workplace.id, TUESDAY_0107)
    assert "Manual availability disabled" in manual_off.reasons

    set_manual_availability(session, ctx["admin"], workplace.id, True)
    schedule.is_cancelled = True
    cancelled = availability_decision(session, ctx["doctor"].id, workplace.id, TUESDAY_0107)
    assert "Schedule cancelled" in cancelled.reasons
    schedule.is_cancelled = False
    schedule.on_leave = True
    leave = availability_decision(session, ctx["doctor"].id, workplace.id, TUESDAY_0107)
    assert "On leave" in leave.reasons


def test_attendance_and_manual_state_are_workplace_specific(ctx):
    session = ctx["session"]
    wp1, _ = _scheduled_doctor(ctx)
    other_facility = create_facility(session, ctx["admin"], name="Clinic Availability", facility_type=FacilityType.CLINIC)
    wp2 = affiliate_doctor(session, user=ctx["doctor_user"], doctor_id=ctx["doctor"].id,
                           facility_id=other_facility.id)
    set_manual_availability(session, ctx["admin"], wp2.id, True)
    result = availability_decision(session, ctx["doctor"].id, wp2.id, TUESDAY_0107)
    assert not result.available
    assert "Not checked in at this workplace" in result.reasons
    assert availability_decision(session, ctx["doctor"].id, wp1.id, TUESDAY_0107).available


def test_overnight_schedule_is_not_supported(ctx):
    workplace = affiliate_doctor(ctx["session"], user=ctx["doctor_user"], doctor_id=ctx["doctor"].id,
                                 facility_id=ctx["hospital"].id)
    with pytest.raises(ValidationError):
        add_schedule(ctx["session"], ctx["admin"], workplace.id, 1, 22 * 60, 2 * 60)
