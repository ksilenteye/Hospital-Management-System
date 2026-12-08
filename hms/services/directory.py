from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from hms.audit import log_audit
from hms.codes import unique_code
from hms.errors import PermissionDenied, ValidationError
from hms.models import (
    ApprovalStatus,
    Appointment,
    Doctor,
    DoctorAttendance,
    Department,
    DoctorAvailability,
    DoctorSchedule,
    DoctorScheduleException,
    DoctorLeave,
    DoctorSpecialization,
    DoctorWorkplace,
    FacilityRequest,
    FacilityStatus,
    FacilityType,
    HealthcareFacility,
    RequestStatus,
    Role,
    Specialization,
    User,
)
from hms.services.auth import require_admin, require_approved_doctor


def create_facility(
    session: Session,
    admin: User,
    *,
    name: str,
    facility_type: FacilityType,
    address: str | None = None,
    city: str | None = None,
    state: str | None = None,
    postal_code: str | None = None,
    phone: str | None = None,
    email: str | None = None,
) -> HealthcareFacility:
    require_admin(admin)
    name = (name or "").strip()
    if not name:
        raise ValidationError("Facility name is required.")
    existing = session.scalar(select(HealthcareFacility).where(HealthcareFacility.name.ilike(name)))
    if existing:
        session.info["hms_duplicate_reused"] = True
        return existing
    facility = HealthcareFacility(
        facility_code=unique_code(session, HealthcareFacility, "facility_code", "FAC"),
        name=name,
        facility_type=facility_type,
        address=address,
        city=city,
        state=state,
        postal_code=postal_code,
        phone=phone,
        email=email,
        status=FacilityStatus.ACTIVE,
        created_by=admin.id,
    )
    session.add(facility)
    session.flush()
    log_audit(session, action="facility.create", actor_user_id=admin.id, entity_type="facility", entity_id=facility.id)
    return facility


def set_facility_status(session: Session, admin: User, facility_id: int, status: FacilityStatus) -> HealthcareFacility:
    require_admin(admin)
    facility = session.get(HealthcareFacility, facility_id)
    if facility is None:
        raise ValidationError("Facility not found.")
    facility.status = status
    if status != FacilityStatus.ACTIVE:
        for workplace in session.scalars(select(DoctorWorkplace).where(DoctorWorkplace.facility_id == facility.id)):
            workplace.active = False
    session.flush()
    return facility



def add_department(session: Session, admin: User, facility_id: int, name: str) -> Department:
    require_admin(admin)
    facility = session.get(HealthcareFacility, facility_id)
    name = (name or "").strip()
    if not facility or facility.status != FacilityStatus.ACTIVE or not name:
        raise ValidationError("Choose an active hospital and enter a department name.")
    row = session.scalar(select(Department).where(
        Department.facility_id == facility_id, Department.name.ilike(name)))
    if row:
        session.info["hms_duplicate_reused"] = True
        row.active = True
        return row
    row = Department(facility_id=facility_id, name=name)
    session.add(row)
    session.flush()
    return row


def assign_doctor_department(session: Session, admin: User, doctor_id: int, facility_id: int, department_id: int | None = None) -> DoctorWorkplace:
    workplace = affiliate_doctor(session, user=admin, doctor_id=doctor_id, facility_id=facility_id, as_admin=True)
    department = session.get(Department, department_id) if department_id else None
    if department and (department.facility_id != facility_id or not department.active):
        raise ValidationError("Choose an active department belonging to this hospital.")
    workplace.department_id = department_id
    session.flush()
    return workplace


def request_facility(session: Session, user: User, **fields) -> FacilityRequest:
    doctor = require_approved_doctor(session, user)
    name = (fields.get("name") or "").strip()
    if not name:
        raise ValidationError("Facility name is required.")
    req = FacilityRequest(
        requesting_doctor_id=doctor.id,
        name=name,
        facility_type=fields.get("facility_type") or FacilityType.CLINIC,
        address=fields.get("address"),
        city=fields.get("city"),
        state=fields.get("state"),
        postal_code=fields.get("postal_code"),
        phone=fields.get("phone"),
        email=fields.get("email"),
        status=RequestStatus.PENDING,
    )
    session.add(req)
    session.flush()
    return req


def review_facility_request(
    session: Session, admin: User, request_id: int, approve: bool, reason: str | None = None
) -> FacilityRequest:
    require_admin(admin)
    req = session.get(FacilityRequest, request_id)
    if req is None or req.status != RequestStatus.PENDING:
        raise ValidationError("Facility request is not pending.")
    req.reviewer_id = admin.id
    req.decision_reason = reason
    req.reviewed_at = datetime.utcnow()
    if approve:
        req.status = RequestStatus.ACCEPTED
        facility = HealthcareFacility(
            facility_code=unique_code(session, HealthcareFacility, "facility_code", "FAC"),
            name=req.name,
            facility_type=req.facility_type,
            address=req.address,
            city=req.city,
            state=req.state,
            postal_code=req.postal_code,
            phone=req.phone,
            email=req.email,
            status=FacilityStatus.ACTIVE,
            created_by=admin.id,
        )
        session.add(facility)
        session.flush()
        req.created_facility_id = facility.id
        doctor = session.get(Doctor, req.requesting_doctor_id)
        if doctor:
            affiliate_doctor(session, user=admin, doctor_id=doctor.id, facility_id=facility.id, as_admin=True)
    else:
        req.status = RequestStatus.REJECTED
    session.flush()
    return req


def affiliate_doctor(
    session: Session, *, user: User, doctor_id: int, facility_id: int, as_admin: bool = False
) -> DoctorWorkplace:
    if as_admin:
        require_admin(user)
    else:
        doctor = require_approved_doctor(session, user)
        if doctor.id != doctor_id:
            raise PermissionDenied("Doctors can only add their own affiliations.")
    facility = session.get(HealthcareFacility, facility_id)
    if facility is None or facility.status != FacilityStatus.ACTIVE:
        raise ValidationError("Only approved, active facilities can be selected.")
    existing = session.scalar(
        select(DoctorWorkplace).where(
            DoctorWorkplace.doctor_id == doctor_id, DoctorWorkplace.facility_id == facility_id
        )
    )
    if existing:
        existing.active = True
        return existing
    wp = DoctorWorkplace(doctor_id=doctor_id, facility_id=facility_id, active=True)
    session.add(wp)
    session.flush()
    return wp


def set_specializations(session: Session, user: User, spec_ids: list[int]) -> None:
    doctor = require_approved_doctor(session, user)
    for row in list(session.scalars(select(DoctorSpecialization).where(DoctorSpecialization.doctor_id == doctor.id))):
        session.delete(row)
    for sid in spec_ids:
        spec = session.get(Specialization, sid)
        if spec is None:
            raise ValidationError("Unknown specialization.")
        session.add(DoctorSpecialization(doctor_id=doctor.id, specialization_id=sid))


def admin_add_specialization(session: Session, admin: User, code: str, name: str) -> Specialization:
    require_admin(admin)
    code = code.strip().lower()
    existing = session.scalar(select(Specialization).where(Specialization.code == code))
    if existing:
        session.info["hms_duplicate_reused"] = True
        return existing
    spec = Specialization(code=code, name=name.strip())
    session.add(spec)
    session.flush()
    return spec


def add_schedule(
    session: Session,
    user: User,
    workplace_id: int,
    weekday: int,
    start_minute: int,
    end_minute: int,
    slot_duration_minutes: int = 30,
) -> DoctorSchedule:
    require_admin(user)
    wp = session.get(DoctorWorkplace, workplace_id)
    doctor = session.get(Doctor, wp.doctor_id) if wp else None
    if (wp is None or not wp.active or doctor is None or doctor.approval_status != ApprovalStatus.APPROVED):
        raise ValidationError("Choose an approved doctor with an active workplace.")
    if (weekday < 0 or weekday > 6 or not (0 <= start_minute < end_minute <= 24 * 60)
            or slot_duration_minutes not in {10, 12, 15, 20, 30, 60}):
        raise ValidationError("Invalid schedule window.")
    _ensure_no_cross_workplace_schedule_overlap(
        session, doctor.id, workplace_id, weekday, start_minute, end_minute,
    )
    row = DoctorSchedule(
        doctor_id=doctor.id,
        workplace_id=workplace_id,
        weekday=weekday,
        start_minute=start_minute,
        end_minute=end_minute,
        slot_duration_minutes=slot_duration_minutes,
    )
    session.add(row)
    session.flush()
    return row


@dataclass(frozen=True)
class ScheduleWindow:
    workplace_id: int
    start_minute: int
    end_minute: int
    slot_duration_minutes: int


def _ensure_no_cross_workplace_schedule_overlap(
    session: Session, doctor_id: int, workplace_id: int, weekday: int,
    start_minute: int, end_minute: int,
) -> None:
    rows = session.scalars(select(DoctorSchedule).where(
        DoctorSchedule.doctor_id == doctor_id,
        DoctorSchedule.workplace_id != workplace_id,
        DoctorSchedule.weekday == weekday,
        DoctorSchedule.is_cancelled.is_(False),
        DoctorSchedule.on_leave.is_(False),
    ))
    for row in rows:
        other = session.get(DoctorWorkplace, row.workplace_id)
        facility = session.get(HealthcareFacility, other.facility_id) if other and other.active else None
        if (facility and facility.status == FacilityStatus.ACTIVE
                and start_minute < row.end_minute and end_minute > row.start_minute):
            raise ValidationError(
                "Doctor working hours cannot overlap across active hospital workplaces. "
                "Adjust the other workplace schedule first."
            )


def schedule_windows_for_date(
    session: Session, doctor_id: int, workplace_id: int, schedule_date: date,
) -> list[ScheduleWindow]:
    """Return date override windows, or the recurring weekday template."""
    workplace = session.get(DoctorWorkplace, workplace_id)
    if workplace is None or not workplace.active:
        return []
    facility = session.get(HealthcareFacility, workplace.facility_id)
    if facility is None or facility.status != FacilityStatus.ACTIVE:
        return []
    exception = session.scalar(select(DoctorScheduleException).where(
        DoctorScheduleException.doctor_id == doctor_id,
        DoctorScheduleException.workplace_id == workplace_id,
        DoctorScheduleException.schedule_date == schedule_date,
    ))
    if exception is not None:
        if not exception.is_available or exception.start_minute is None or exception.end_minute is None:
            return []
        return [ScheduleWindow(workplace_id, exception.start_minute, exception.end_minute,
                               exception.slot_duration_minutes)]
    rows = session.scalars(select(DoctorSchedule).where(
        DoctorSchedule.doctor_id == doctor_id,
        DoctorSchedule.workplace_id == workplace_id,
        DoctorSchedule.weekday == schedule_date.weekday(),
        DoctorSchedule.is_cancelled.is_(False),
        DoctorSchedule.on_leave.is_(False),
    ))
    return [ScheduleWindow(workplace_id, row.start_minute, row.end_minute,
                           getattr(row, "slot_duration_minutes", 30)) for row in rows]


def set_schedule_exception(
    session: Session, user: User, workplace_id: int, schedule_date: date, *,
    available: bool, start_minute: int | None = None, end_minute: int | None = None,
    slot_duration_minutes: int = 30, note: str = "",
) -> DoctorScheduleException:
    require_admin(user)
    workplace = session.get(DoctorWorkplace, workplace_id)
    doctor = session.get(Doctor, workplace.doctor_id) if workplace else None
    if workplace is None or not workplace.active or doctor is None:
        raise ValidationError("Choose an active doctor workplace.")
    if schedule_date < date.today():
        raise ValidationError("Past dates cannot be changed in the schedule calendar.")
    if available and (
        start_minute is None or end_minute is None or not (0 <= start_minute < end_minute <= 24 * 60)
        or slot_duration_minutes not in {10, 12, 15, 20, 30, 60}
    ):
        raise ValidationError("Choose valid hours and a slot duration that fits the working block.")
    if available:
        for other in session.scalars(select(DoctorWorkplace).where(
            DoctorWorkplace.doctor_id == doctor.id,
            DoctorWorkplace.id != workplace_id,
            DoctorWorkplace.active.is_(True),
        )):
            for window in schedule_windows_for_date(session, doctor.id, other.id, schedule_date):
                if start_minute < window.end_minute and end_minute > window.start_minute:
                    raise ValidationError(
                        "Doctor working hours cannot overlap across active hospital workplaces. "
                        "Adjust the other workplace schedule first."
                    )
    if not available:
        start_minute = end_minute = None
    day_start = datetime.combine(schedule_date, time.min)
    day_end = day_start.replace(hour=23, minute=59, second=59)
    bookings = list(session.scalars(select(Appointment).where(
        Appointment.doctor_id == doctor.id,
        Appointment.starts_at >= day_start,
        Appointment.starts_at <= day_end,
        Appointment.status.notin_(["cancelled", "no_show"]),
    )))
    for appointment in bookings:
        start = appointment.starts_at.hour * 60 + appointment.starts_at.minute
        duration = ((appointment.ends_at - appointment.starts_at).seconds // 60
                    if appointment.ends_at else 30)
        if (not available or start < start_minute or start + duration > end_minute):
            raise ValidationError(
                f"This date already has a booking at {appointment.starts_at:%H:%M}. Resolve that booking before changing the date."
            )
    row = session.scalar(select(DoctorScheduleException).where(
        DoctorScheduleException.doctor_id == doctor.id,
        DoctorScheduleException.workplace_id == workplace_id,
        DoctorScheduleException.schedule_date == schedule_date,
    ))
    if row is None:
        row = DoctorScheduleException(doctor_id=doctor.id, workplace_id=workplace_id,
                                      schedule_date=schedule_date)
        session.add(row)
    row.is_available = available
    row.start_minute = start_minute
    row.end_minute = end_minute
    row.slot_duration_minutes = slot_duration_minutes
    row.note = (note or "").strip() or None
    session.flush()
    return row


def replace_weekly_schedules(
    session: Session, user: User, workplace_id: int, weekdays: list[int],
    start_minute: int, end_minute: int, slot_duration_minutes: int = 30,
) -> list[DoctorSchedule]:
    require_admin(user)
    workplace = session.get(DoctorWorkplace, workplace_id)
    doctor = session.get(Doctor, workplace.doctor_id) if workplace else None
    weekdays = sorted(set(weekdays))
    if workplace is None or not workplace.active or doctor is None:
        raise ValidationError("Choose an active doctor workplace.")
    if (not weekdays or any(day < 0 or day > 6 for day in weekdays)
            or not (0 <= start_minute < end_minute <= 24 * 60)
            or slot_duration_minutes not in {10, 12, 15, 20, 30, 60}):
        raise ValidationError("Choose weekdays and a valid schedule window.")
    for weekday in weekdays:
        _ensure_no_cross_workplace_schedule_overlap(
            session, doctor.id, workplace_id, weekday, start_minute, end_minute,
        )
    for row in session.scalars(select(DoctorSchedule).where(
        DoctorSchedule.doctor_id == doctor.id,
        DoctorSchedule.workplace_id == workplace_id,
        DoctorSchedule.weekday.in_(weekdays),
        DoctorSchedule.is_cancelled.is_(False),
    )):
        row.is_cancelled = True
    created = []
    for weekday in weekdays:
        row = DoctorSchedule(doctor_id=doctor.id, workplace_id=workplace_id, weekday=weekday,
                             start_minute=start_minute, end_minute=end_minute,
                             slot_duration_minutes=slot_duration_minutes)
        session.add(row)
        created.append(row)
    session.flush()
    return created


def set_schedule_flags(session: Session, user: User, schedule_id: int, *, cancelled: bool | None = None, on_leave: bool | None = None):
    require_admin(user)
    row = session.get(DoctorSchedule, schedule_id)
    if row is None:
        raise PermissionDenied("Schedule not found.")
    will_be_active = (cancelled is False if cancelled is not None else not row.is_cancelled)
    will_be_working = (on_leave is False if on_leave is not None else not row.on_leave)
    if will_be_active and will_be_working:
        _ensure_no_cross_workplace_schedule_overlap(
            session, row.doctor_id, row.workplace_id, row.weekday,
            row.start_minute, row.end_minute,
        )
    if cancelled is not None:
        row.is_cancelled = cancelled
    if on_leave is not None:
        row.on_leave = on_leave
    session.flush()
    return row


def set_manual_availability(session: Session, user: User, workplace_id: int, available: bool) -> DoctorAvailability:
    require_admin(user)
    wp = session.get(DoctorWorkplace, workplace_id)
    doctor = session.get(Doctor, wp.doctor_id) if wp else None
    if wp is None or doctor is None:
        raise ValidationError("Workplace not found.")
    row = session.scalar(
        select(DoctorAvailability).where(
            DoctorAvailability.doctor_id == doctor.id, DoctorAvailability.workplace_id == workplace_id
        )
    )
    if row is None:
        row = DoctorAvailability(doctor_id=doctor.id, workplace_id=workplace_id, is_available=available)
        session.add(row)
    else:
        row.is_available = available
        row.updated_at = datetime.utcnow()
    session.flush()
    return row


def check_in(session: Session, user: User, workplace_id: int) -> DoctorAttendance:
    doctor = require_approved_doctor(session, user)
    wp = session.get(DoctorWorkplace, workplace_id)
    if wp is None or wp.doctor_id != doctor.id:
        raise PermissionDenied("Workplace not found.")
    open_row = session.scalar(
        select(DoctorAttendance).where(
            DoctorAttendance.doctor_id == doctor.id,
            DoctorAttendance.workplace_id == workplace_id,
            DoctorAttendance.check_out_at.is_(None),
        )
    )
    if open_row:
        return open_row
    row = DoctorAttendance(doctor_id=doctor.id, workplace_id=workplace_id, check_in_at=datetime.utcnow())
    session.add(row)
    session.flush()
    return row


def check_out(session: Session, user: User, workplace_id: int) -> DoctorAttendance:
    doctor = require_approved_doctor(session, user)
    row = session.scalar(
        select(DoctorAttendance).where(
            DoctorAttendance.doctor_id == doctor.id,
            DoctorAttendance.workplace_id == workplace_id,
            DoctorAttendance.check_out_at.is_(None),
        )
    )
    if row is None:
        raise ValidationError("No open check-in at this workplace.")
    row.check_out_at = datetime.utcnow()
    session.flush()
    return row


def _minutes_now(now: datetime) -> int:
    return now.hour * 60 + now.minute


@dataclass(frozen=True)
class AvailabilityDecision:
    available: bool
    reasons: tuple[str, ...]


def availability_decision(
    session: Session, doctor_id: int, workplace_id: int, now: datetime | None = None
) -> AvailabilityDecision:
    """Evaluate availability from persisted state using local wall time.

    `now` may be an aware local datetime for deterministic callers. For
    backwards compatibility, a naive datetime is interpreted as UTC, matching
    the application's existing naive-UTC attendance timestamps.
    Schedule intervals include their start and exclude their end.
    """
    wp = session.get(DoctorWorkplace, workplace_id)
    if wp is None or not wp.active or wp.doctor_id != doctor_id:
        return AvailabilityDecision(False, ("Workplace inactive or not assigned to this doctor",))
    if now is None:
        local_now = datetime.now().astimezone()
    elif now.tzinfo is None:
        local_now = now.replace(tzinfo=timezone.utc).astimezone()
    else:
        # An aware injected clock declares the local/workplace timezone.
        local_now = now
    utc_now = local_now.astimezone(timezone.utc).replace(tzinfo=None)
    minute = _minutes_now(local_now)
    schedules = schedule_windows_for_date(session, doctor_id, workplace_id, local_now.date())
    reasons: list[str] = []
    if not schedules:
        exception = session.scalar(select(DoctorScheduleException).where(
            DoctorScheduleException.doctor_id == doctor_id,
            DoctorScheduleException.workplace_id == workplace_id,
            DoctorScheduleException.schedule_date == local_now.date(),
        ))
        if exception is not None:
            reasons.append(exception.note or "Marked unavailable for this date")
        else:
            weekly_rows = list(session.scalars(select(DoctorSchedule).where(
                DoctorSchedule.doctor_id == doctor_id,
                DoctorSchedule.workplace_id == workplace_id,
                DoctorSchedule.weekday == local_now.weekday(),
            )))
            if not weekly_rows:
                reasons.append("No schedule for today")
            else:
                if any(row.on_leave for row in weekly_rows):
                    reasons.append("On leave")
                if any(row.is_cancelled for row in weekly_rows):
                    reasons.append("Schedule cancelled")
                if not reasons:
                    reasons.append("No schedule for today")
    elif not any(s.start_minute <= minute < s.end_minute for s in schedules):
        reasons.append("Outside scheduled hours")

    attendance = session.scalar(select(DoctorAttendance.id).where(
        DoctorAttendance.doctor_id == doctor_id,
        DoctorAttendance.workplace_id == workplace_id,
        DoctorAttendance.check_out_at.is_(None),
    ))
    if not attendance:
        reasons.append("Not checked in at this workplace")
    manual_state = session.scalar(select(DoctorAvailability).where(
        DoctorAvailability.doctor_id == doctor_id,
        DoctorAvailability.workplace_id == workplace_id,
    ))
    if manual_state is None or not manual_state.is_available:
        reasons.append("Manual availability disabled")

    leave_now=session.scalar(select(DoctorLeave.id).where(DoctorLeave.doctor_id==doctor_id,
        DoctorLeave.status=="approved",DoctorLeave.starts_at<=utc_now,DoctorLeave.ends_at>utc_now))
    if leave_now:
        reasons.append("Approved leave")
    return AvailabilityDecision(not reasons, tuple(reasons) if reasons else ("Available",))


def is_currently_available(session: Session, doctor_id: int, workplace_id: int, now: datetime | None = None) -> bool:
    """Compatibility wrapper; use availability_decision for display details."""
    return availability_decision(session, doctor_id, workplace_id, now).available



def admin_replace_weekly_schedules(session: Session, admin: User, doctor_id: int, workplace_id: int,
                                   weekdays: list[int], start_minute: int, end_minute: int,
                                   appointments_per_hour: int) -> list[DoctorSchedule]:
    require_admin(admin)
    doctor = session.get(Doctor, doctor_id)
    workplace = session.get(DoctorWorkplace, workplace_id)
    if not doctor or not workplace or workplace.doctor_id != doctor.id or not workplace.active:
        raise ValidationError("Choose a doctor with an active assigned workplace.")
    weekdays = sorted(set(weekdays))
    if not weekdays or any(d not in range(7) for d in weekdays) or not (0 <= start_minute < end_minute <= 1440):
        raise ValidationError("Choose working days and valid start/end hours.")
    if appointments_per_hour not in range(1, 7) or appointments_per_hour < doctor.minimum_appointments_per_hour:
        raise ValidationError(f"Schedule capacity must meet the doctor's management minimum ({doctor.minimum_appointments_per_hour}/hour).")
    slot = 60 // appointments_per_hour
    from datetime import timedelta
    active_bookings=list(session.scalars(select(Appointment).where(Appointment.doctor_id==doctor.id,
        Appointment.status.notin_(["cancelled","no_show"]),Appointment.starts_at>=datetime.now())))
    for appointment in active_bookings:
        minute=appointment.starts_at.hour*60+appointment.starts_at.minute
        duration=((appointment.ends_at-appointment.starts_at).seconds//60) if appointment.ends_at else 30
        if (appointment.starts_at.weekday() not in weekdays or minute<start_minute or minute+duration>end_minute
                or (minute-start_minute)%slot):
            raise ValidationError(f"Existing appointment #{appointment.id} falls outside the proposed schedule; resolve it before changing weekly hours.")
    for row in session.scalars(select(DoctorSchedule).where(DoctorSchedule.doctor_id==doctor.id,
            DoctorSchedule.workplace_id==workplace.id,DoctorSchedule.is_cancelled.is_(False))):
        row.is_cancelled=True
    created=[]
    for weekday in weekdays:
        row=DoctorSchedule(doctor_id=doctor.id, workplace_id=workplace.id, weekday=weekday,
            start_minute=start_minute, end_minute=end_minute, slot_duration_minutes=slot,
            appointments_per_hour=appointments_per_hour)
        session.add(row); created.append(row)
    session.flush()
    log_audit(session, action="doctor.schedule_set_by_management", actor_user_id=admin.id,
              entity_type="doctor", entity_id=doctor.id)
    return created



def admin_set_schedule_exception(session: Session, admin: User, doctor_id: int, workplace_id: int,
                                 schedule_date: date, *, available: bool, start_minute: int | None=None,
                                 end_minute: int | None=None, appointments_per_hour: int=2,
                                 note: str="") -> DoctorScheduleException:
    require_admin(admin)
    doctor=session.get(Doctor,doctor_id); workplace=session.get(DoctorWorkplace,workplace_id)
    if not doctor or not workplace or workplace.doctor_id!=doctor.id or not workplace.active:
        raise ValidationError("Choose an active assigned doctor workplace.")
    if schedule_date<date.today(): raise ValidationError("Past dates cannot be changed.")
    if appointments_per_hour<doctor.minimum_appointments_per_hour or appointments_per_hour>6:
        raise ValidationError("Schedule must meet the management minimum capacity.")
    if available and (start_minute is None or end_minute is None or not 0<=start_minute<end_minute<=1440):
        raise ValidationError("Choose valid working hours.")
    day_start=datetime.combine(schedule_date,time.min); day_end=day_start.replace(hour=23,minute=59,second=59)
    booked=list(session.scalars(select(Appointment).where(Appointment.doctor_id==doctor.id,Appointment.starts_at>=day_start,
        Appointment.starts_at<=day_end,Appointment.status.notin_(["cancelled","no_show"]))))
    if booked and not available: raise ValidationError("This date has existing appointments; use an approved leave request to make the doctor absent.")
    slot=60//appointments_per_hour
    for appt in booked:
        minute=appt.starts_at.hour*60+appt.starts_at.minute
        duration=((appt.ends_at-appt.starts_at).seconds//60) if appt.ends_at else 30
        if minute<start_minute or minute+duration>end_minute or (minute-start_minute)%slot:
            raise ValidationError(f"Existing appointment #{appt.id} would no longer fit these hours.")
    row=session.scalar(select(DoctorScheduleException).where(DoctorScheduleException.doctor_id==doctor.id,
        DoctorScheduleException.workplace_id==workplace.id,DoctorScheduleException.schedule_date==schedule_date))
    if row is None:
        row=DoctorScheduleException(doctor_id=doctor.id,workplace_id=workplace.id,schedule_date=schedule_date); session.add(row)
    row.is_available=available; row.start_minute=start_minute if available else None; row.end_minute=end_minute if available else None
    row.appointments_per_hour=appointments_per_hour; row.slot_duration_minutes=slot; row.note=note.strip() or None
    session.flush(); return row

def doctor_set_appointment_capacity(session: Session, user: User, workplace_id: int, rate: int) -> None:
    doctor=require_approved_doctor(session,user)
    workplace=session.get(DoctorWorkplace,workplace_id)
    if not workplace or workplace.doctor_id != doctor.id or not workplace.active:
        raise PermissionDenied("Active assigned workplace not found.")
    if rate < doctor.minimum_appointments_per_hour or rate > 6:
        raise ValidationError(f"Capacity must be between the management minimum ({doctor.minimum_appointments_per_hour}/hour) and 6/hour.")
    slot=60//rate
    for row in session.scalars(select(DoctorSchedule).where(DoctorSchedule.doctor_id==doctor.id,
            DoctorSchedule.workplace_id==workplace_id,DoctorSchedule.is_cancelled.is_(False))):
        row.appointments_per_hour=rate; row.slot_duration_minutes=slot
    for row in session.scalars(select(DoctorScheduleException).where(DoctorScheduleException.doctor_id==doctor.id,
            DoctorScheduleException.workplace_id==workplace_id,DoctorScheduleException.is_available.is_(True),
            DoctorScheduleException.schedule_date>=date.today())):
        row.appointments_per_hour=rate; row.slot_duration_minutes=slot
    session.flush()


def list_active_facilities(session: Session) -> list[HealthcareFacility]:
    return list(
        session.scalars(
            select(HealthcareFacility).where(HealthcareFacility.status == FacilityStatus.ACTIVE).order_by(HealthcareFacility.name)
        )
    )


def public_doctor_directory(session: Session) -> list[Doctor]:
    return list(
        session.scalars(
            select(Doctor)
            .join(User, User.id == Doctor.user_id)
            .where(Doctor.approval_status == ApprovalStatus.APPROVED)
            .order_by(Doctor.full_name)
        )
    )


def minutes_to_label(minute: int) -> str:
    return time(hour=minute // 60, minute=minute % 60).strftime("%H:%M")
