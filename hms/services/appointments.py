from datetime import datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from hms.audit import log_audit
from hms.errors import PermissionDenied, ValidationError
from hms.models import (Appointment, Doctor, DoctorLeave, DoctorNurseAssignment, DoctorSchedule, DoctorWorkplace, NurseAssignment,
                        Patient, Role, User, NotificationCategory, HealthcareFacility, FacilityStatus, ApprovalStatus,
                        WardRoundVisit)
from hms.services.auth import require_approved_doctor, require_patient, require_user
from hms.services.notifications import send_notification
from hms.services.directory import schedule_windows_for_date


def book_appointment(session: Session, patient_user: User, doctor_id: int, starts_at: datetime, appointment_type: str, reason: str = "") -> Appointment:
    patient = require_patient(session, patient_user)
    doctor = session.get(Doctor, doctor_id)
    now = datetime.now()
    if doctor is None or doctor.approval_status.value != "approved" or doctor.user.account_status.value != "active":
        raise ValidationError("Choose an active, approved doctor.")
    if starts_at <= now or not appointment_type.strip():
        raise ValidationError("Choose a future appointment time and type.")
    if starts_at.date() > now.date() + timedelta(days=7):
        raise ValidationError("Patient appointments can only be booked up to 7 days ahead.")
    minute = starts_at.hour * 60 + starts_at.minute
    workplace_rows = list(session.scalars(select(DoctorWorkplace).where(
        DoctorWorkplace.doctor_id == doctor.id, DoctorWorkplace.active.is_(True)
    )))
    windows = [window for workplace in workplace_rows
               for window in schedule_windows_for_date(session, doctor.id, workplace.id, starts_at.date())
               if window.start_minute <= minute < window.end_minute]
    scheduled = next((window for window in windows
                      if (minute - window.start_minute) % window.slot_duration_minutes == 0
                      and minute + window.slot_duration_minutes <= window.end_minute
                      and starts_at.second == 0 and starts_at.microsecond == 0), None)
    if scheduled is None:
        raise ValidationError("That time is outside the doctor's published schedule.")
    overlaps_across_workplaces = [window for window in windows
        if window.workplace_id != scheduled.workplace_id
        and window.start_minute < minute + scheduled.slot_duration_minutes
        and window.end_minute > minute]
    if overlaps_across_workplaces:
        raise ValidationError("The doctor's published hours overlap across hospital workplaces. Contact management to correct the schedule.")
    ends_at = starts_at + timedelta(minutes=scheduled.slot_duration_minutes)
    leave = session.scalar(select(DoctorLeave.id).where(
        DoctorLeave.doctor_id == doctor.id, DoctorLeave.status == "approved",
        DoctorLeave.starts_at < ends_at, DoctorLeave.ends_at > starts_at,
    ))
    if leave:
        raise ValidationError("The doctor is marked as unavailable for that time.")
    ward_rounds = list(session.scalars(select(WardRoundVisit).where(
        WardRoundVisit.doctor_id == doctor.id, WardRoundVisit.scheduled_at < ends_at)))
    if any(row.scheduled_at + timedelta(minutes=row.duration_minutes) > starts_at for row in ward_rounds):
        raise ValidationError("The doctor is scheduled for a ward round at that time.")
    nearby = list(session.scalars(select(Appointment).where(
        Appointment.doctor_id == doctor.id,
        Appointment.starts_at >= starts_at - timedelta(minutes=60),
        Appointment.starts_at < ends_at,
        Appointment.status.notin_(["cancelled", "no_show"]),
    )))
    if any((row.ends_at or row.starts_at + timedelta(minutes=30)) > starts_at
           for row in nearby):
        raise ValidationError("That slot was just booked. Choose another time.")
    appointment = Appointment(patient_id=patient.id, doctor_id=doctor.id, starts_at=starts_at,
                              ends_at=ends_at,
                              appointment_type=appointment_type.strip(), reason=reason.strip() or None)
    try:
        with session.begin_nested():
            session.add(appointment)
            session.flush()
    except IntegrityError as exc:
        raise ValidationError("That slot was just booked. Choose another time.") from exc
    log_audit(session, action="appointment.booked", actor_user_id=patient_user.id,
              entity_type="appointment", entity_id=appointment.id)
    send_notification(
        session, recipient_user_id=doctor.user_id, title="Appointment booked",
        message=f"An appointment was booked for {appointment.starts_at:%Y-%m-%d %H:%M}. Open Appointments for encounter details.",
        category=NotificationCategory.APPOINTMENT, entity_type="appointment", entity_id=appointment.id,
        dedupe_key=f"appointment-booked-doctor-{appointment.id}",
    )
    for nurse_user_id in session.scalars(select(DoctorNurseAssignment.nurse_user_id).where(
        DoctorNurseAssignment.doctor_id == doctor.id, DoctorNurseAssignment.active.is_(True)
    )):
        send_notification(
            session, recipient_user_id=nurse_user_id, title="Appointment added to doctor queue",
            message="A patient appointment was booked. Review the assigned doctor’s shared appointment queue.",
            category=NotificationCategory.APPOINTMENT, entity_type="appointment", entity_id=appointment.id,
            dedupe_key=f"appointment-booked-nurse-{appointment.id}",
        )
    return appointment



def leave_rebooking_options(session: Session, appointment: Appointment, *, limit: int = 30):
    """Candidates: same doctor's next 30 days, or another doctor's original time."""
    from datetime import time
    from hms.models import FacilityStatus, HealthcareFacility
    from hms.services.directory import schedule_windows_for_date
    day_start=datetime.combine(appointment.starts_at.date(),time.min)
    day_end=day_start+timedelta(days=1)
    doctors=list(session.scalars(select(Doctor).where(Doctor.approval_status==ApprovalStatus.APPROVED)))
    options=[]; same_doctor_count=0
    for doctor in doctors:
        if not doctor.user or doctor.user.account_status.value!="active":
            continue
        if doctor.id!=appointment.doctor_id:
            candidate_starts=[appointment.starts_at]
        else:
            candidate_starts=[]
            for offset in range(0,31):
                day=(datetime.now()+timedelta(days=offset)).date()
                workplaces=list(session.scalars(select(DoctorWorkplace).where(DoctorWorkplace.doctor_id==doctor.id,DoctorWorkplace.active.is_(True))))
                for wp in workplaces:
                    fac=session.get(HealthcareFacility,wp.facility_id)
                    if not fac or fac.status!=FacilityStatus.ACTIVE: continue
                    for window in schedule_windows_for_date(session,doctor.id,wp.id,day):
                        for minute in range(window.start_minute,window.end_minute,window.slot_duration_minutes):
                            start=datetime.combine(day,time(minute//60,minute%60))
                            if start>datetime.now() and minute+window.slot_duration_minutes<=window.end_minute:
                                candidate_starts.append(start)
        workplaces=list(session.scalars(select(DoctorWorkplace).where(DoctorWorkplace.doctor_id==doctor.id,DoctorWorkplace.active.is_(True))))
        for wp in workplaces:
            fac=session.get(HealthcareFacility,wp.facility_id)
            if not fac or fac.status!=FacilityStatus.ACTIVE: continue
            for start in candidate_starts:
                if start <= datetime.now(): continue
                for window in schedule_windows_for_date(session,doctor.id,wp.id,start.date()):
                    minute=start.hour*60+start.minute
                    if not (window.start_minute<=minute and minute+window.slot_duration_minutes<=window.end_minute and (minute-window.start_minute)%window.slot_duration_minutes==0): continue
                    end=start+timedelta(minutes=window.slot_duration_minutes)
                    if session.scalar(select(DoctorLeave.id).where(DoctorLeave.doctor_id==doctor.id,DoctorLeave.status=="approved",DoctorLeave.starts_at<end,DoctorLeave.ends_at>start)): continue
                    rounds=list(session.scalars(select(WardRoundVisit).where(
                        WardRoundVisit.doctor_id==doctor.id, WardRoundVisit.scheduled_at<end)))
                    if any(r.scheduled_at+timedelta(minutes=r.duration_minutes)>start for r in rounds): continue
                    conflicts=list(session.scalars(select(Appointment).where(Appointment.doctor_id==doctor.id,Appointment.id!=appointment.id,Appointment.status.notin_(["cancelled","no_show"]),Appointment.starts_at<end)))
                    if any((x.ends_at or x.starts_at+timedelta(minutes=30))>start for x in conflicts): continue
                    if doctor.id==appointment.doctor_id:
                        if same_doctor_count>=limit: continue
                        same_doctor_count+=1
                    options.append((doctor,start,end,fac.name))
    return options


def change_leave_affected_appointment(session: Session, patient_user: User, appointment_id: int,
                                      doctor_id: int, starts_at: datetime) -> Appointment:
    patient=require_patient(session,patient_user)
    appointment=session.get(Appointment,appointment_id)
    if not appointment or appointment.patient_id!=patient.id or not appointment.needs_reschedule:
        raise PermissionDenied("This appointment is not awaiting your change.")
    option=next((row for row in leave_rebooking_options(session,appointment,limit=500)
                 if row[0].id==doctor_id and row[1]==starts_at),None)
    if option is None: raise ValidationError("That doctor/time is no longer available. Refresh and choose another.")
    doctor,start,end,facility=option
    old_doctor_id=appointment.doctor_id
    appointment.doctor_id=doctor.id; appointment.starts_at=start; appointment.ends_at=end
    appointment.room_id=None; appointment.needs_reschedule=False; appointment.absence_leave_id=None
    appointment.status="booked"; appointment.updated_at=datetime.utcnow()
    session.flush()
    log_audit(session,action="appointment.changed_after_leave",actor_user_id=patient_user.id,
        entity_type="appointment",entity_id=appointment.id,details={"doctor_id":doctor.id,"starts_at":start.isoformat()})
    send_notification(session,recipient_user_id=doctor.user_id,title="Appointment reassigned",
        message=f"An appointment was moved to {start:%Y-%m-%d %H:%M}.",category=NotificationCategory.APPOINTMENT,
        entity_type="appointment",entity_id=appointment.id,dedupe_key=f"appointment-leave-updated-doctor-{appointment.id}-{start.isoformat()}")
    return appointment

def list_appointments(session: Session, user: User) -> list[Appointment]:
    require_user(session, user.id)
    query = select(Appointment)
    if user.role == Role.PATIENT:
        patient = require_patient(session, user)
        query = query.where(Appointment.patient_id == patient.id)
    elif user.role == Role.DOCTOR:
        doctor = require_approved_doctor(session, user)
        query = query.where(Appointment.doctor_id == doctor.id)
    elif user.role == Role.NURSE:
        if user.account_status.value != "active":
            raise PermissionDenied("Nurse account is not active.")
        assigned_doctors = select(DoctorNurseAssignment.doctor_id).where(
            DoctorNurseAssignment.nurse_user_id == user.id,
            DoctorNurseAssignment.active.is_(True),
        )
        query = query.where(
            Appointment.status.in_(["booked", "arrived", "ready"]),
            Appointment.doctor_id.in_(assigned_doctors),
        )
    else:
        raise PermissionDenied("This role cannot view appointment details.")
    return list(session.scalars(query.order_by(Appointment.starts_at)))


def update_appointment(session: Session, user: User, appointment_id: int, status: str) -> Appointment:
    appointment = session.get(Appointment, appointment_id)
    if appointment is None:
        raise ValidationError("Appointment not found.")
    if user.role == Role.PATIENT:
        patient = require_patient(session, user)
        allowed = {"cancelled"} if appointment.patient_id == patient.id and appointment.status in {"booked", "arrived", "ready"} else set()
    elif user.role == Role.NURSE:
        if user.account_status.value != "active":
            raise PermissionDenied("Nurse account is not active.")
        assigned_to_doctor = session.scalar(select(DoctorNurseAssignment.id).where(
            DoctorNurseAssignment.nurse_user_id == user.id,
            DoctorNurseAssignment.doctor_id == appointment.doctor_id,
            DoctorNurseAssignment.active.is_(True),
        ))
        if not assigned_to_doctor:
            raise PermissionDenied("Appointment is not assigned to your doctor queue.")
        allowed = {"arrived"} if appointment.status == "booked" else {"ready"} if appointment.status == "arrived" else {"no_show"} if appointment.status == "ready" else set()
    elif user.role == Role.DOCTOR:
        doctor = require_approved_doctor(session, user)
        if appointment.doctor_id == doctor.id:
            allowed = {"in_progress"} if appointment.status == "ready" else {"completed"} if appointment.status == "in_progress" else {"cancelled"} if appointment.status in {"booked", "arrived", "ready"} else set()
        else:
            allowed = set()
    else:
        allowed = set()
    if status not in allowed:
        raise PermissionDenied("You cannot make that appointment update.")
    if status == "no_show" and datetime.now() < appointment.starts_at + timedelta(minutes=15):
        raise ValidationError("Mark no-show only after the appointment start time and 15-minute grace period.")
    appointment.status = status
    if status == "cancelled":
        appointment.needs_reschedule = False
        appointment.absence_leave_id = None
    appointment.updated_at = datetime.utcnow()
    log_audit(session, action=f"appointment.{status}", actor_user_id=user.id,
              entity_type="appointment", entity_id=appointment.id)
    session.flush()
    if status == "ready":
        doctor = session.get(Doctor, appointment.doctor_id)
        if doctor:
            send_notification(
                session, recipient_user_id=doctor.user_id, title="Patient ready for consultation",
                message="A patient was marked ready in the nurse queue. Open Appointments to continue.",
                category=NotificationCategory.APPOINTMENT, entity_type="appointment", entity_id=appointment.id,
                dedupe_key=f"appointment-ready-{appointment.id}",
            )
    return appointment
