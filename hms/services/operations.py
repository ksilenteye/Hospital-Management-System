from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from hms.audit import log_audit
from hms.errors import PermissionDenied, ValidationError
from hms.models import (
    AccountStatus, AccessHistory, Admission, AdmissionHistory, ApprovalStatus, Bed, ClinicalEntryAccessGrant, DiagnosticBooking,
    DiagnosticReferral, DiagnosticResult, DiagnosticService, DiagnosticSlot, Doctor,
    DiagnosticResultVersion,
    DoctorLeave, DoctorPatientAccess, DoctorWorkplace, FacilityRoom, HealthcareFacility, WardRoundVisit, Appointment,
    NurseAssignment, ObservationAccessGrant, Patient, PrivacyRequest, ReportAccessGrant,
    RequestStatus, Role, User, Ward, DoctorPatientAccess, NotificationCategory, RestrictedRecordAccess,
)
from hms.services.auth import require_admin, require_approved_doctor, require_patient, require_user
from hms.services.notifications import send_notification


def add_room(session: Session, admin: User, facility_id: int, name: str) -> FacilityRoom:
    require_admin(admin)
    facility = session.get(HealthcareFacility, facility_id)
    name = (name or "").strip()
    if not facility or facility.status.value != "active" or not name:
        raise ValidationError("Choose an active facility and enter a room name.")
    existing = session.scalar(select(FacilityRoom).where(
        FacilityRoom.facility_id == facility_id, FacilityRoom.name.ilike(name)))
    if existing:
        session.info["hms_duplicate_reused"] = True
        return existing
    room = FacilityRoom(facility_id=facility_id, name=name, created_by_user_id=admin.id)
    session.add(room)
    session.flush()
    log_audit(session, action="room.created", actor_user_id=admin.id, entity_type="facility_room", entity_id=room.id)
    return room



def request_doctor_leave(session: Session, user: User, starts_at: datetime, ends_at: datetime, reason: str = "") -> DoctorLeave:
    doctor=require_approved_doctor(session,user)
    if starts_at < datetime.now() or ends_at <= starts_at:
        raise ValidationError("Choose a future leave period with an end after its start.")
    overlap=session.scalar(select(DoctorLeave.id).where(DoctorLeave.doctor_id==doctor.id,
        DoctorLeave.status.in_(["pending","approved"]),DoctorLeave.starts_at<ends_at,DoctorLeave.ends_at>starts_at))
    if overlap: raise ValidationError("This leave request overlaps another pending or approved request.")
    row=DoctorLeave(doctor_id=doctor.id,starts_at=starts_at,ends_at=ends_at,
        reason=reason.strip() or None,created_by_user_id=user.id,status="pending")
    session.add(row); session.flush()
    send_notification(session,recipient_user_id=user.id,title="Leave request submitted",
        message=f"Your leave request #{row.id} is awaiting management review.",category=NotificationCategory.SYSTEM,
        entity_type="doctor_leave",entity_id=row.id,dedupe_key=f"leave-request-{row.id}")
    return row


def review_doctor_leave(session: Session, admin: User, leave_id: int, approve: bool, note: str = "") -> DoctorLeave:
    require_admin(admin)
    row=session.get(DoctorLeave,leave_id)
    if not row or row.status!="pending": raise ValidationError("Leave request is not pending.")
    row.status="approved" if approve else "rejected"
    row.reviewed_by_user_id=admin.id; row.reviewed_at=datetime.utcnow(); row.decision_note=note.strip() or None
    doctor=session.get(Doctor,row.doctor_id)
    if approve:
        appointments=list(session.scalars(select(Appointment).where(Appointment.doctor_id==row.doctor_id,
            Appointment.status.in_(["booked","arrived","ready"]),Appointment.starts_at<row.ends_at,
            Appointment.starts_at>=row.starts_at-timedelta(hours=2))))
        for appt in appointments:
            appt_end=appt.ends_at or appt.starts_at+timedelta(minutes=30)
            if appt_end<=row.starts_at: continue
            appt.needs_reschedule=True; appt.absence_leave_id=row.id
            patient=session.get(Patient,appt.patient_id)
            if patient:
                send_notification(session,recipient_user_id=patient.user_id,title="Appointment needs a new time or doctor",
                    message=f"Dr. {doctor.full_name if doctor else 'your doctor'} is away during your appointment on {appt.starts_at:%Y-%m-%d %H:%M}. Open My appointments to choose another time with this doctor or an available doctor at the same time.",
                    category=NotificationCategory.APPOINTMENT,entity_type="appointment",entity_id=appt.id,
                    dedupe_key=f"leave-change-needed-{appt.id}-{row.id}")
    session.flush()
    log_audit(session,action=f"doctor.leave_{row.status}",actor_user_id=admin.id,
        entity_type="doctor_leave",entity_id=row.id)
    if doctor:
        send_notification(session,recipient_user_id=doctor.user_id,title=f"Leave request {row.status}",
            message=f"Your leave request #{row.id} was {row.status}. {row.decision_note or ''}",
            category=NotificationCategory.SYSTEM,entity_type="doctor_leave",entity_id=row.id,
            dedupe_key=f"leave-decision-{row.id}")
    return row


def add_ward_round_visit(session: Session, admin: User, admission_id: int, doctor_id: int,
                         scheduled_at: datetime, duration_minutes: int=15, note: str="") -> WardRoundVisit:
    require_admin(admin)
    admission=session.get(Admission,admission_id); doctor=session.get(Doctor,doctor_id)
    if not admission or admission.status!="admitted" or not doctor or doctor.approval_status!=ApprovalStatus.APPROVED:
        raise ValidationError("Choose an active admission and approved doctor.")
    bed=session.get(Bed,admission.bed_id); ward=session.get(Ward,bed.ward_id) if bed else None
    facility=session.get(HealthcareFacility,ward.facility_id) if ward else None
    assigned=session.scalar(select(DoctorWorkplace.id).where(DoctorWorkplace.doctor_id==doctor_id,
        DoctorWorkplace.facility_id==facility.id if facility else -1,DoctorWorkplace.active.is_(True)))
    if not facility or facility.status.value!="active" or not assigned:
        raise ValidationError("The doctor must be assigned to the patient's active hospital to schedule a bedside visit.")
    if scheduled_at < datetime.now() or duration_minutes not in {10,15,20,30,45,60}:
        raise ValidationError("Choose a future visit time and a supported duration.")
    end_at=scheduled_at+timedelta(minutes=duration_minutes)
    conflicts=list(session.scalars(select(Appointment).where(Appointment.doctor_id==doctor_id,
        Appointment.status.notin_(["cancelled","no_show"]),Appointment.starts_at<end_at)))
    if any((appt.ends_at or appt.starts_at+timedelta(minutes=30))>scheduled_at for appt in conflicts):
        raise ValidationError("The doctor has an overlapping appointment at that time.")
    round_conflict=list(session.scalars(select(WardRoundVisit).where(WardRoundVisit.doctor_id==doctor_id,
        WardRoundVisit.scheduled_at<end_at)))
    if any(round.scheduled_at+timedelta(minutes=round.duration_minutes)>scheduled_at for round in round_conflict):
        raise ValidationError("The doctor already has an overlapping ward-round visit.")
    row=WardRoundVisit(admission_id=admission_id,doctor_id=doctor_id,scheduled_at=scheduled_at,
        duration_minutes=duration_minutes,note=note.strip() or None,created_by_user_id=admin.id)
    session.add(row); session.flush()
    send_notification(session,recipient_user_id=doctor.user_id,title="Ward-round visit scheduled",
        message=f"A bedside visit is scheduled for {scheduled_at:%Y-%m-%d %H:%M} (admission #{admission_id}). Open your calendar for the ward and bed.",
        category=NotificationCategory.APPOINTMENT,entity_type="ward_round",entity_id=row.id,
        dedupe_key=f"ward-round-{row.id}")
    return row

def set_doctor_leave(session: Session, admin: User, doctor_id: int, starts_at: datetime, ends_at: datetime, reason: str = "") -> DoctorLeave:
    require_admin(admin)
    doctor = session.get(Doctor, doctor_id)
    if not doctor or doctor.approval_status != ApprovalStatus.APPROVED or ends_at <= starts_at:
        raise ValidationError("Choose an approved doctor and a valid leave interval.")
    from hms.models import Appointment
    possible = list(session.scalars(select(Appointment).where(
        Appointment.doctor_id == doctor_id,
          Appointment.starts_at >= starts_at - timedelta(minutes=60),
          Appointment.starts_at < ends_at,
        Appointment.status.notin_(["cancelled", "no_show"]),
      )))
    if any((appt.ends_at or appt.starts_at + timedelta(minutes=30)) > starts_at
           for appt in possible):
        raise ValidationError("Resolve existing appointments before recording leave for that interval.")
    row = DoctorLeave(doctor_id=doctor_id, starts_at=starts_at, ends_at=ends_at,
                      reason=reason.strip() or None, created_by_user_id=admin.id)
    try:
        with session.begin_nested():
            session.add(row)
            session.flush()
    except IntegrityError as exc:
        raise ValidationError("Doctor leave entry conflicts with another update.") from exc
    log_audit(session, action="doctor.leave_recorded", actor_user_id=admin.id, entity_type="doctor_leave", entity_id=row.id)
    return row


def assign_appointment_room(session: Session, admin: User, appointment_id: int, room_id: int | None) -> None:
    require_admin(admin)
    from hms.models import Appointment
    appointment = session.get(Appointment, appointment_id)
    if not appointment or appointment.status in {"cancelled", "no_show"}:
        raise ValidationError("Appointment not found or no longer active.")
    room = session.get(FacilityRoom, room_id) if room_id else None
    if room_id and (not room or not room.active):
        raise ValidationError("Choose an active consultation room.")
    if room:
        works = session.scalar(select(DoctorWorkplace.id).where(
            DoctorWorkplace.doctor_id == appointment.doctor_id,
            DoctorWorkplace.facility_id == room.facility_id,
            DoctorWorkplace.active.is_(True),
        ))
        if not works:
            raise ValidationError("The selected room is not at this doctor's active workplace.")
        proposed_end = appointment.ends_at or appointment.starts_at + timedelta(minutes=30)
        overlaps = list(session.scalars(select(Appointment).where(
            Appointment.room_id == room.id,
            Appointment.id != appointment.id,
            Appointment.status.notin_(["cancelled", "no_show"]),
            Appointment.starts_at < proposed_end,
        )))
        if any((row.ends_at or row.starts_at + timedelta(minutes=30)) > appointment.starts_at
               for row in overlaps):
            raise ValidationError("That room is already allocated during this appointment.")
    try:
        with session.begin_nested():
            appointment.room_id = room_id
            session.flush()
    except IntegrityError as exc:
        raise ValidationError("That room is already allocated at this time.") from exc
    log_audit(session, action="appointment.room_assigned", actor_user_id=admin.id,
              entity_type="appointment", entity_id=appointment.id, details={"room_id": room_id})


def calendar_appointments(session: Session, user: User, starts_at: datetime, ends_at: datetime):
    actor = require_user(session, user.id)
    from hms.models import Appointment
    if ends_at <= starts_at:
        raise ValidationError("Choose a valid calendar date range.")
    query = select(Appointment).where(Appointment.starts_at >= starts_at, Appointment.starts_at < ends_at)
    if actor.role == Role.DOCTOR:
        doctor = require_approved_doctor(session, actor)
        query = query.where(Appointment.doctor_id == doctor.id)
    elif actor.role == Role.NURSE:
        if actor.account_status != AccountStatus.ACTIVE:
            raise PermissionDenied("Active nurse access is required.")
        allowed_patients = select(NurseAssignment.patient_id).where(
            NurseAssignment.nurse_user_id == actor.id, NurseAssignment.active.is_(True))
        query = query.where(Appointment.patient_id.in_(allowed_patients))
    elif actor.role != Role.ADMIN:
        raise PermissionDenied("Patients cannot access staff calendar views.")
    return list(session.scalars(query.order_by(Appointment.starts_at)))


def add_ward(session: Session, admin: User, facility_id: int, name: str) -> Ward:
    require_admin(admin)
    facility = session.get(HealthcareFacility, facility_id)
    if not facility or facility.status.value != "active" or not name.strip():
        raise ValidationError("Choose an active facility and enter a ward name.")
    name = name.strip()
    existing = session.scalar(select(Ward).where(Ward.facility_id == facility_id, Ward.name.ilike(name)))
    if existing:
        session.info["hms_duplicate_reused"] = True
        return existing
    row = Ward(facility_id=facility_id, name=name)
    session.add(row)
    session.flush()
    return row


def add_bed(session: Session, admin: User, ward_id: int, name: str) -> Bed:
    require_admin(admin)
    ward = session.get(Ward, ward_id)
    facility=session.get(HealthcareFacility,ward.facility_id) if ward else None
    if not ward or not ward.active or not facility or facility.status.value!="active" or not name.strip():
        raise ValidationError("Choose an active ward and enter a bed name.")
    name = name.strip()
    existing = session.scalar(select(Bed).where(Bed.ward_id == ward_id, Bed.name.ilike(name)))
    if existing:
        session.info["hms_duplicate_reused"] = True
        return existing
    row = Bed(ward_id=ward_id, name=name)
    session.add(row)
    session.flush()
    return row


def admit_patient(session: Session, admin: User, patient_id: int, bed_id: int, reason: str, treating_doctor_id: int | None = None) -> Admission:
    require_admin(admin)
    patient, bed = session.get(Patient, patient_id), session.get(Bed, bed_id)
    ward=session.get(Ward,bed.ward_id) if bed else None
    facility=session.get(HealthcareFacility,ward.facility_id) if ward else None
    if not patient or not bed or not bed.active or not facility or facility.status.value!="active" or not reason.strip():
        raise ValidationError("Choose a patient, available bed in an active hospital, and admission reason.")
    if session.scalar(select(Admission.id).where(Admission.bed_id == bed_id, Admission.status == "admitted")):
        raise ValidationError("That bed is already occupied.")
    if session.scalar(select(Admission.id).where(Admission.patient_id == patient_id, Admission.status == "admitted")):
        raise ValidationError("Patient is already admitted.")
    if treating_doctor_id:
        doctor = session.get(Doctor, treating_doctor_id)
        if not doctor or doctor.approval_status != ApprovalStatus.APPROVED:
            raise ValidationError("Choose an approved treating doctor.")
    row = Admission(patient_id=patient_id, bed_id=bed_id, treating_doctor_id=treating_doctor_id,
                    admitted_by_user_id=admin.id, admission_reason=reason.strip())
    try:
        with session.begin_nested():
            session.add(row)
            session.flush()
    except IntegrityError as exc:
        raise ValidationError("Patient or bed has already been admitted in another transaction.") from exc
    session.add(AdmissionHistory(admission_id=row.id, to_bed_id=bed_id, action="admitted", actor_user_id=admin.id))
    log_audit(session, action="patient.admitted", actor_user_id=admin.id, entity_type="admission", entity_id=row.id)
    return row


def transfer_bed(session: Session, admin: User, admission_id: int, new_bed_id: int, note: str = "") -> Admission:
    require_admin(admin)
    row, bed = session.get(Admission, admission_id), session.get(Bed, new_bed_id)
    ward=session.get(Ward,bed.ward_id) if bed else None
    facility=session.get(HealthcareFacility,ward.facility_id) if ward else None
    if not row or row.status != "admitted" or not bed or not bed.active or not facility or facility.status.value!="active":
        raise ValidationError("Choose an active admission and bed in an active hospital.")
    if session.scalar(select(Admission.id).where(Admission.bed_id == bed.id, Admission.status == "admitted")):
        raise ValidationError("That bed is already occupied.")
    old_bed = row.bed_id
    try:
        with session.begin_nested():
            row.bed_id = bed.id
            session.flush()
    except IntegrityError as exc:
        raise ValidationError("That bed was occupied by another admission.") from exc
    session.add(AdmissionHistory(admission_id=row.id, from_bed_id=old_bed, to_bed_id=bed.id,
                                 action="transferred", note=note.strip() or None, actor_user_id=admin.id))
    session.flush()
    return row


def discharge_patient(session: Session, admin: User, admission_id: int, summary: str) -> Admission:
    require_admin(admin)
    row = session.get(Admission, admission_id)
    if not row or row.status != "admitted" or not summary.strip():
        raise ValidationError("An active admission and documented discharge summary are required.")
    row.status, row.discharged_at, row.discharge_summary = "discharged", datetime.utcnow(), summary.strip()
    session.add(AdmissionHistory(admission_id=row.id, from_bed_id=row.bed_id, action="discharged",
                                 note=summary.strip(), actor_user_id=admin.id))
    log_audit(session, action="patient.discharged", actor_user_id=admin.id, entity_type="admission", entity_id=row.id)
    session.flush()
    return row


def patient_admissions(session: Session, user: User, patient_id: int) -> list[Admission]:
    actor = require_user(session, user.id)
    if actor.role == Role.PATIENT:
        patient = require_patient(session, actor)
        if patient.id != patient_id:
            raise PermissionDenied("Cannot view another patient's admission information.")
    elif actor.role == Role.DOCTOR:
        doctor = require_approved_doctor(session, actor)
        if not session.scalar(select(Admission.id).where(Admission.patient_id == patient_id, Admission.treating_doctor_id == doctor.id)):
            raise PermissionDenied("You are not the treating doctor for this admission.")
    elif actor.role == Role.NURSE:
        if not session.scalar(select(NurseAssignment.id).where(NurseAssignment.patient_id == patient_id,
                NurseAssignment.nurse_user_id == actor.id, NurseAssignment.active.is_(True))):
            raise PermissionDenied("Patient is not assigned to your nursing care.")
    else:
        raise PermissionDenied("Administrator admission management does not include clinical browsing.")
    return list(session.scalars(select(Admission).where(Admission.patient_id == patient_id).order_by(Admission.admitted_at.desc())))


def create_diagnostic_service(session: Session, admin: User, code: str, name: str, service_type: str, requires_referral: bool = False) -> DiagnosticService:
    require_admin(admin)
    if not code.strip() or not name.strip() or service_type not in {"laboratory", "imaging"}:
        raise ValidationError("Enter a service code/name and choose laboratory or imaging.")
    existing = session.scalar(select(DiagnosticService).where(DiagnosticService.code == code.strip().upper()))
    if existing:
        session.info["hms_duplicate_reused"] = True
        return existing
    row = DiagnosticService(code=code.strip().upper(), name=name.strip(), service_type=service_type,
                            requires_referral=requires_referral, created_by_user_id=admin.id)
    session.add(row)
    session.flush()
    return row


def create_diagnostic_slot(session: Session, admin: User, service_id: int, starts_at: datetime, capacity: int = 1) -> DiagnosticSlot:
    require_admin(admin)
    service = session.get(DiagnosticService, service_id)
    if not service or not service.active or starts_at <= datetime.now() or capacity < 1:
        raise ValidationError("Choose an active service, future slot, and positive capacity.")
    row = DiagnosticSlot(service_id=service_id, starts_at=starts_at, capacity=capacity)
    session.add(row)
    session.flush()
    return row


def issue_diagnostic_referral(session: Session, user: User, patient_id: int, service_id: int, reason: str) -> DiagnosticReferral:
    doctor = require_approved_doctor(session, user)
    if not session.scalar(select(DoctorPatientAccess.id).where(DoctorPatientAccess.doctor_id == doctor.id,
            DoctorPatientAccess.patient_id == patient_id, DoctorPatientAccess.active.is_(True))):
        raise PermissionDenied("An active doctor-patient relationship is required to refer.")
    service = session.get(DiagnosticService, service_id)
    if not service or not service.active or not reason.strip():
        raise ValidationError("Choose an active diagnostic service and provide a referral reason.")
    referral = DiagnosticReferral(patient_id=patient_id, doctor_id=doctor.id, service_id=service_id, reason=reason.strip())
    session.add(referral)
    session.flush()
    return referral


def book_diagnostic(session: Session, user: User, slot_id: int, referral_id: int | None = None) -> DiagnosticBooking:
    patient = require_patient(session, user)
    slot = session.get(DiagnosticSlot, slot_id)
    service = session.get(DiagnosticService, slot.service_id) if slot else None
    if not slot or not slot.active or not service or not service.active:
        raise ValidationError("Choose an available diagnostic slot.")
    referral = session.get(DiagnosticReferral, referral_id) if referral_id else None
    if service.requires_referral and (not referral or referral.patient_id != patient.id or referral.service_id != service.id or referral.status != "active"):
        raise ValidationError("A valid doctor referral is required for this service.")
    try:
        result = session.execute(update(DiagnosticSlot).where(
            DiagnosticSlot.id == slot.id, DiagnosticSlot.active.is_(True),
            DiagnosticSlot.reserved_count < DiagnosticSlot.capacity,
        ).values(reserved_count=DiagnosticSlot.reserved_count + 1))
        if result.rowcount != 1:
            raise ValidationError("That diagnostic slot is full; choose another time.")
        row = DiagnosticBooking(patient_id=patient.id, service_id=service.id, slot_id=slot.id,
                                referral_id=referral.id if referral else None,
                                referred_by_doctor_id=referral.doctor_id if referral else None,
                                starts_at=slot.starts_at)
        session.add(row)
        session.flush()
    except IntegrityError as exc:
        raise ValidationError("That diagnostic slot could not be booked.") from exc
    return row


def submit_diagnostic_result(session: Session, admin: User, booking_id: int, result_text: str) -> DiagnosticResult:
    require_admin(admin)
    booking = session.get(DiagnosticBooking, booking_id)
    if not booking or booking.status not in {"checked_in", "in_progress", "completed", "result_uploaded"} or not result_text.strip():
        raise ValidationError("Check in or start the booking and enter result text.")
    result = session.scalar(select(DiagnosticResult).where(DiagnosticResult.booking_id == booking_id))
    correction = result is not None
    if result is None:
        result = DiagnosticResult(booking_id=booking_id, entered_by_user_id=admin.id)
        session.add(result)
    result.entered_by_user_id = admin.id
    result.result_text = result_text.strip()
    result.result_type = "text"
    result.test_date = datetime.utcnow().date()
    result.image_path = None
    result.readings = None
    result.uploaded_at = datetime.utcnow()
    result.status = "pending_verification"
    result.verified_by_user_id = None
    result.verified_at = None
    result.released_at = None
    booking.status = "result_uploaded"
    booking.completed_at = booking.completed_at or datetime.utcnow()
    session.flush()
    version = session.scalar(select(DiagnosticResultVersion).where(
        DiagnosticResultVersion.result_id == result.id
    ).order_by(DiagnosticResultVersion.version_number.desc()))
    session.add(DiagnosticResultVersion(
        result_id=result.id, version_number=(version.version_number + 1 if version else 1),
        result_text=result.result_text, result_type=result.result_type, test_date=result.test_date,
        image_path=result.image_path, readings=result.readings, edited_by_user_id=admin.id,
        edit_note="Corrected result" if correction else "Initial result upload",
    ))
    log_audit(session, action="diagnostic.result_corrected" if correction else "diagnostic.result_uploaded",
              actor_user_id=admin.id, entity_type="diagnostic_result", entity_id=result.id,
              details={"booking_id": booking_id, "result_type": result.result_type})
    session.flush()
    return result


def verify_diagnostic_result(session: Session, user: User, result_id: int) -> DiagnosticResult:
    doctor = require_approved_doctor(session, user)
    result = session.get(DiagnosticResult, result_id)
    booking = session.get(DiagnosticBooking, result.booking_id) if result else None
    if not result or not booking or result.status != "pending_verification":
        raise ValidationError("Pending diagnostic result not found.")
    from hms.services.diagnostics import _doctor_for_result
    _doctor_for_result(session, user, booking)
    result.status, result.verified_by_user_id, result.verified_at = "verified", user.id, datetime.utcnow()
    session.flush()
    return result


def release_diagnostic_result(session: Session, user: User, result_id: int) -> DiagnosticResult:
    doctor = require_approved_doctor(session, user)
    result = session.get(DiagnosticResult, result_id)
    booking = session.get(DiagnosticBooking, result.booking_id) if result else None
    if not result or not booking or result.status != "verified" or result.verified_by_user_id != user.id:
        raise PermissionDenied("Only the verifying doctor can release a verified result.")
    from hms.services.diagnostics import _doctor_for_result
    _doctor_for_result(session, user, booking)
    result.status, result.released_at = "released", datetime.utcnow()
    session.flush()
    return result


def released_diagnostic_results(session: Session, user: User):
    patient = require_patient(session, user)
    return list(session.scalars(select(DiagnosticResult).join(DiagnosticBooking).where(
        DiagnosticBooking.patient_id == patient.id, DiagnosticResult.status == "released").order_by(DiagnosticResult.released_at.desc())))


def submit_privacy_request(session: Session, user: User, scope: str, message: str, target_doctor_id: int | None = None) -> PrivacyRequest:
    patient = require_patient(session, user)
    if scope not in {"relationship_review", "privacy_review", "revoke_relationship", "revoke_record_grants"} or not message.strip():
        raise ValidationError("Choose a supported request scope and provide a message.")
    if scope == "revoke_relationship" and not target_doctor_id:
        raise ValidationError("Select the doctor whose relationship should be revoked.")
    row = PrivacyRequest(patient_id=patient.id, scope=scope, target_doctor_id=target_doctor_id,
                         message=message.strip(), status="pending")
    session.add(row)
    session.flush()
    log_audit(session, action="privacy.request_submitted", actor_user_id=user.id, entity_type="privacy_request", entity_id=row.id)
    return row


def review_privacy_request(session: Session, admin: User, request_id: int, approve: bool, note: str) -> PrivacyRequest:
    require_admin(admin)
    row = session.get(PrivacyRequest, request_id)
    if not row or row.status != "pending" or not note.strip():
        raise ValidationError("A pending request and review note are required.")
    row.status, row.reviewed_by_user_id, row.review_note = ("reviewed" if approve else "rejected"), admin.id, note.strip()
    row.reviewed_at = datetime.utcnow()
    if approve and row.scope == "revoke_relationship":
        relation = session.scalar(select(DoctorPatientAccess).where(
            DoctorPatientAccess.patient_id == row.patient_id,
            DoctorPatientAccess.doctor_id == row.target_doctor_id,
            DoctorPatientAccess.active.is_(True)))
        if relation:
            relation.active, relation.revoked_at = False, datetime.utcnow()
            for grant in session.scalars(select(ReportAccessGrant).where(
                ReportAccessGrant.patient_id == row.patient_id, ReportAccessGrant.doctor_id == row.target_doctor_id,
                ReportAccessGrant.active.is_(True))):
                grant.active, grant.revoked_at = False, datetime.utcnow()
            for model in (ObservationAccessGrant, ClinicalEntryAccessGrant):
                for grant in session.scalars(select(model).where(
                    model.patient_id == row.patient_id, model.doctor_id == row.target_doctor_id,
                    model.active.is_(True))):
                    grant.active, grant.revoked_at = False, datetime.utcnow()
            for grant in session.scalars(select(RestrictedRecordAccess).where(
                RestrictedRecordAccess.patient_id == row.patient_id,
                RestrictedRecordAccess.doctor_id == row.target_doctor_id,
                RestrictedRecordAccess.revoked_at.is_(None))):
                grant.revoked_at = datetime.utcnow()
    elif approve and row.scope == "revoke_record_grants":
        doctor_filter = (ReportAccessGrant.doctor_id == row.target_doctor_id) if row.target_doctor_id else True
        for grant in session.scalars(select(ReportAccessGrant).where(
            ReportAccessGrant.patient_id == row.patient_id, doctor_filter, ReportAccessGrant.active.is_(True))):
            grant.active, grant.revoked_at = False, datetime.utcnow()
        for model in (ObservationAccessGrant, ClinicalEntryAccessGrant):
            doctor_filter = (model.doctor_id == row.target_doctor_id) if row.target_doctor_id else True
            for grant in session.scalars(select(model).where(
                model.patient_id == row.patient_id, doctor_filter, model.active.is_(True))):
                grant.active, grant.revoked_at = False, datetime.utcnow()
        doctor_filter = (RestrictedRecordAccess.doctor_id == row.target_doctor_id) if row.target_doctor_id else True
        for grant in session.scalars(select(RestrictedRecordAccess).where(
            RestrictedRecordAccess.patient_id == row.patient_id, doctor_filter,
            RestrictedRecordAccess.revoked_at.is_(None))):
            grant.revoked_at = datetime.utcnow()
    log_audit(session, action="privacy.request_reviewed", actor_user_id=admin.id, entity_type="privacy_request", entity_id=row.id,
              details={"approved": approve})
    session.flush()
    patient = session.get(Patient, row.patient_id)
    if patient:
        send_notification(session, recipient_user_id=patient.user_id,
            title="Privacy request reviewed",
            message=f"Request #{row.id} status: {row.status}. {row.review_note}",
            category=NotificationCategory.SYSTEM, entity_type="privacy_request", entity_id=row.id,
            dedupe_key=f"privacy-review-{row.id}")
    return row
