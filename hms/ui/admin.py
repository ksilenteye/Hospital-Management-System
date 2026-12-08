from __future__ import annotations

import streamlit as st
from datetime import date, datetime, time, timedelta
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from hms.audit import query_admin_access_history, query_admin_audit_logs
from hms.errors import HMSError
from hms.models import (
    AccountStatus,
    AccessHistory,
    AccessRequest,
    Appointment,
    ApprovalStatus,
    AuditEvent,
    Doctor,
    DoctorAttendance,
    DoctorNurseAssignment,
    EmergencyAccessGrant,
    EmergencyAccessRequest,
    EmergencyDisclosure,
    EmergencyPostReview,
    FacilityRoom,
    DoctorWorkplace,
    Department,
    DoctorLeave,
    WardRoundVisit,
    DoctorSchedule,
    DoctorScheduleException,
    FacilityRequest,
    FacilityStatus,
    FacilityType,
    HealthcareFacility,
    MedicalReport,
    Nurse,
    NurseAssignment,
    Patient,
    PatientDuplicateReview,
    PatientObservation,
    RequestStatus,
    Role,
    Specialization,
    StaffInvitation,
    Ward,
    Bed,
    Admission,
    AdmissionHistory,
    DiagnosticBooking,
    AIModelRegistry,
    DiagnosticResult,
    DiagnosticResultVersion,
    DiagnosticService,
    DiagnosticSlot,
    PrivacyRequest,
    User,
)
from hms.services import access as access_svc
from hms.services import directory as dir_svc
from hms.services.auth import require_admin, review_doctor, set_account_status
from hms.services.nursing import (NURSING_TASK_CATEGORIES, add_task_type, assign_patient,
                                  assign_nurse_to_doctor, create_nurse, create_task, list_task_types,
                                  set_nurse_doctor_assignment_active,
                                  set_task_type_active)
from hms.services.accounts import (
    create_doctor_invitation, flag_possible_duplicate, resolve_duplicate_review,
    review_patient_identity,
)
from hms.config import Settings
from hms.services import clinical as clinical_svc
from hms.services import operations as ops_svc
from hms.services import diagnostics as diagnostic_svc
from hms.ui.common import appointment_day_groups, mutation_feedback
from hms.ml.inference import artifact_path, validate_diabetes_features


def render_admin(session: Session, user: User, settings: Settings) -> None:
    require_admin(user)
    st.title("Administrator portal")
    st.caption("Admins do not receive unrestricted clinical browsing access.")
    page = st.sidebar.radio(
        "Admin menu",
        ["Overview", "Facilities", "Operations & calendar", "Admissions", "Diagnostics", "Privacy requests", "Doctors", "Accounts", "Patient identity & duplicates", "Medicine catalogue", "Nursing task types", "Specializations", "Emergency requests", "Audit"],
    )
    if page == "Overview":
        st.metric("Patients", session.query(Patient).count())
        st.metric("Doctors", session.query(Doctor).count())
        st.metric("Nurses", session.query(Nurse).count())
        st.metric("Appointments", session.query(Appointment).count())
        pending = session.query(AccessRequest).filter(AccessRequest.status == RequestStatus.PENDING).count()
        pending += session.query(EmergencyAccessRequest).filter(EmergencyAccessRequest.status == RequestStatus.PENDING).count()
        st.metric("Pending access requests", pending)
        st.metric("Active admissions", session.query(Admission).filter(Admission.status == "admitted").count())
        st.metric("Pending doctor approvals", session.query(Doctor).filter(Doctor.approval_status == ApprovalStatus.PENDING).count())
        st.subheader("Recent activity")
        for event in session.scalars(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(8)):
            st.caption(f"{event.created_at} · {event.action} · User #{event.actor_user_id or 'system'}")
        _admin_doctor_status_cards(session)
    elif page == "Facilities":
        _facilities(session, user)
    elif page == "Operations & calendar":
        _operations_calendar(session, user)
    elif page == "Admissions":
        _admissions(session, user)
    elif page == "Diagnostics":
        _diagnostics(session, user, settings)
    elif page == "Privacy requests":
        _privacy_requests(session, user)
    elif page == "Doctors":
        _doctors(session, user, settings)
    elif page == "Accounts":
        _accounts(session, user)
    elif page == "Patient identity & duplicates":
        _patient_identity(session, user)
    elif page == "Medicine catalogue":
        _medicine_catalogue(session, user)
    elif page == "Nursing task types":
        _nursing_task_types(session, user)
    elif page == "Specializations":
        _specs(session, user)
    elif page == "Emergency requests":
        _emergency(session, user)
    else:
        _audit(session)


def _medicine_catalogue(session, user):
    st.subheader("Medicine catalogue")
    st.caption("Enter items from the institution's approved catalogue. This prototype does not supply medical advice or validate drug interactions.")
    with st.form("medicine_catalogue_item"):
        name = st.text_input("Medicine name")
        composition = st.text_input("Composition or salt (optional)")
        strength = st.text_input("Strength")
        dosage_form = st.text_input("Dosage form")
        submitted = st.form_submit_button("Add medicine")
    if submitted:
        try:
            clinical_svc.add_medication_catalogue_item(
                session, user, name=name, composition=composition, strength=strength, dosage_form=dosage_form
            )
            if not mutation_feedback(session, "Medicine catalogue item"):
                st.rerun()
        except HMSError as exc:
            st.error(str(exc))
    st.subheader("Active catalogue items")
    for item in clinical_svc.active_medications(session):
        st.write(f"{item.name} · {item.composition or 'composition not specified'} · {item.strength} · {item.dosage_form}")


def _facilities(session, user):
    st.caption("Set up this hospital in one place: hospital → departments, consultation rooms, and wards → beds within each ward. For example, add Cardiology, Room 12, Ward A, then beds A-01 and A-02. Appointments and Admissions use these entries; they do not create duplicates.")
    with st.form("newfac"):
        name=st.text_input("Hospital name")
        city=st.text_input("City")
        if st.form_submit_button("Create hospital"):
            try:
                dir_svc.create_facility(session,user,name=name,facility_type=FacilityType.HOSPITAL,city=city)
                if not mutation_feedback(session, "Hospital", action="created"): st.rerun()
            except HMSError as exc: st.error(str(exc))
    facilities=list(session.scalars(select(HealthcareFacility).order_by(HealthcareFacility.name)))
    active=[f for f in facilities if f.status==FacilityStatus.ACTIVE]
    for fac in facilities:
        status="Active" if fac.status==FacilityStatus.ACTIVE else "Inactive"
        st.write(f"**{fac.name}** · {fac.facility_code} · {status}")
        if fac.status==FacilityStatus.ACTIVE:
            if st.button("Deactivate hospital",key=f"fd_{fac.id}"):
                dir_svc.set_facility_status(session,user,fac.id,FacilityStatus.INACTIVE); st.rerun()
        elif st.button("Reactivate hospital",key=f"fr_{fac.id}"):
            dir_svc.set_facility_status(session,user,fac.id,FacilityStatus.ACTIVE); st.rerun()
    if active:
        fmap={f.name:f.id for f in active}
        st.subheader("Departments")
        with st.form("facility_department_form"):
            fname=st.selectbox("Hospital for department",list(fmap),key="dept_facility")
            dept_name=st.text_input("Department name",placeholder="Cardiology")
            if st.form_submit_button("Add department"):
                try: dir_svc.add_department(session,user,fmap[fname],dept_name); dup=mutation_feedback(session, "Department"); st.rerun() if not dup else None
                except HMSError as exc: st.error(str(exc))
        st.subheader("Consultation rooms")
        st.caption("Example: Room 12 or OPD-3. Assign a room to a booked appointment in Operations & calendar.")
        with st.form("facility_room_form"):
            fname=st.selectbox("Hospital for room",list(fmap),key="room_facility")
            room_name=st.text_input("Room name or number")
            if st.form_submit_button("Add consultation room"):
                try: ops_svc.add_room(session,user,fmap[fname],room_name); dup=mutation_feedback(session, "Room"); st.rerun() if not dup else None
                except HMSError as exc: st.error(str(exc))
        st.subheader("Wards and beds")
        with st.form("facility_ward_form"):
            fname=st.selectbox("Hospital for ward",list(fmap),key="facility_ward_fac")
            ward_name=st.text_input("Ward name",placeholder="Ward A")
            if st.form_submit_button("Add ward"):
                try: ops_svc.add_ward(session,user,fmap[fname],ward_name); dup=mutation_feedback(session, "Ward"); st.rerun() if not dup else None
                except HMSError as exc: st.error(str(exc))
        wards=list(session.scalars(select(Ward).where(Ward.active.is_(True))))
        if wards:
            wmap={f"{w.name} · {session.get(HealthcareFacility,w.facility_id).name}":w.id for w in wards
                  if session.get(HealthcareFacility,w.facility_id) and session.get(HealthcareFacility,w.facility_id).status==FacilityStatus.ACTIVE}
            if wmap:
                with st.form("facility_bed_form"):
                    wlabel=st.selectbox("Ward for bed",list(wmap))
                    bed_name=st.text_input("Bed identifier",placeholder="A-01")
                    if st.form_submit_button("Add bed"):
                        try: ops_svc.add_bed(session,user,wmap[wlabel],bed_name); dup=mutation_feedback(session, "Bed"); st.rerun() if not dup else None
                        except HMSError as exc: st.error(str(exc))
        st.subheader("Assign doctors to this hospital")
        st.caption("Doctors cannot add their own hospital affiliation. Management assigns a workplace and department here.")
        docs=list(session.scalars(select(Doctor).where(Doctor.approval_status==ApprovalStatus.APPROVED).order_by(Doctor.full_name)))
        if docs:
            with st.form("facility_doctor_assignment"):
                doctor_label=st.selectbox("Doctor",docs,format_func=lambda d:f"{d.full_name} · {d.doctor_code}")
                fname=st.selectbox("Hospital",list(fmap),key="assign_facility")
                depts=list(session.scalars(select(Department).where(Department.facility_id==fmap[fname],Department.active.is_(True))))
                dept=st.selectbox("Department",[None,*depts],format_func=lambda d:"No department" if d is None else d.name)
                if st.form_submit_button("Assign doctor"):
                    try: dir_svc.assign_doctor_department(session,user,doctor_label.id,fmap[fname],dept.id if dept else None); st.success("Doctor assignment saved."); st.rerun()
                    except HMSError as exc: st.error(str(exc))
        for fac in facilities:
            departments=list(session.scalars(select(Department).where(Department.facility_id==fac.id,Department.active.is_(True))))
            rooms=list(session.scalars(select(FacilityRoom).where(FacilityRoom.facility_id==fac.id)))
            fac_wards=list(session.scalars(select(Ward).where(Ward.facility_id==fac.id)))
            with st.expander(f"{fac.name} · facility map"):
                st.write("**Departments:** " + (", ".join(d.name for d in departments) or "none"))
                st.write("**Consultation rooms:** " + (", ".join(f"{r.name}{'' if r.active else ' (inactive)'}" for r in rooms) or "none"))
                if fac_wards:
                    for ward in fac_wards:
                        beds=list(session.scalars(select(Bed).where(Bed.ward_id==ward.id)))
                        st.write(f"**Ward {ward.name}:** " + (", ".join(b.name for b in beds) or "no beds configured"))
                else: st.write("**Wards:** none")
            for wp in session.scalars(select(DoctorWorkplace).where(DoctorWorkplace.facility_id==fac.id)):
                doctor=session.get(Doctor,wp.doctor_id); department=session.get(Department,wp.department_id) if wp.department_id else None
                st.caption(f"{doctor.full_name if doctor else 'Doctor'} · {department.name if department else 'No department'} · {'active' if wp.active and fac.status==FacilityStatus.ACTIVE else 'inactive'}")
    st.subheader("Facility requests")
    for req in session.scalars(select(FacilityRequest).where(FacilityRequest.status==RequestStatus.PENDING)):
        st.write(f"#{req.id} {req.name} from doctor #{req.requesting_doctor_id}")
        reason=st.text_input("Decision reason",key=f"frnote{req.id}")
        if st.button("Approve request",key=f"fa{req.id}"):
            dir_svc.review_facility_request(session,user,req.id,True,reason); st.rerun()
        if st.button("Reject request",key=f"fj{req.id}"):
            dir_svc.review_facility_request(session,user,req.id,False,reason); st.rerun()


def _doctors(session, user, settings):
    _admin_doctor_status_cards(session)
    st.subheader("Invite a doctor")
    st.caption("Email delivery is not configured. For local development only, enable HMS_LOCAL_TOKEN_DISPLAY to reveal a single-use invitation token. Never enable token display on a shared or production system.")
    specs = list(session.scalars(select(Specialization).order_by(Specialization.name)))
    with st.form("invite_doctor"):
        name = st.text_input("Doctor name")
        email = st.text_input("Doctor email")
        license_number = st.text_input("License number")
        qualification = st.text_input("Qualification")
        phone = st.text_input("Phone")
        chosen_specs = st.multiselect("Specializations", specs, format_func=lambda row: row.name)
        submitted = st.form_submit_button("Create doctor invitation")
    if submitted:
        if not settings.local_token_display:
            st.error("No email delivery is configured and local token display is disabled. Set HMS_LOCAL_TOKEN_DISPLAY=true only for a private local demonstration.")
        else:
            try:
                invite, raw_token = create_doctor_invitation(
                    session, user, email=email, full_name=name, license_number=license_number,
                    qualification=qualification, phone=phone, department=None,
                    specialization_ids=[row.id for row in chosen_specs],
                )
                st.success(f"Invitation created for {invite.email}; expires {invite.expires_at:%Y-%m-%d %H:%M} UTC. Account remains pending administrator approval after password setup.")
                st.warning("LOCAL DEVELOPMENT INVITATION TOKEN — shown once. Do not share in an insecure channel.")
                st.code(f"?invite={raw_token}")
            except HMSError as exc:
                st.error(str(exc))
    invitations = list(session.scalars(select(StaffInvitation).where(StaffInvitation.role == Role.DOCTOR).order_by(StaffInvitation.id.desc()).limit(100)))
    if invitations:
        st.subheader("Doctor invitations")
        for invite in invitations:
            status = "accepted" if invite.used_at else ("expired" if invite.expires_at <= datetime.utcnow() else "pending")
            st.caption(f"{invite.email} · {status} · expires {invite.expires_at:%Y-%m-%d %H:%M} UTC")
    st.subheader("Doctor approvals")
    for doc in session.scalars(select(Doctor).where(Doctor.approval_status == ApprovalStatus.PENDING)):
        st.write(f"{doc.doctor_code} {doc.full_name} license={doc.license_number}")
        if st.button("Approve", key=f"da{doc.id}"):
            review_doctor(session, user, doc.id, True)
            st.rerun()
        if st.button("Reject", key=f"dj{doc.id}"):
            review_doctor(session, user, doc.id, False)
            st.rerun()
    _doctor_scheduling(session, user)


def _admin_doctor_status_cards(session):
    st.subheader("Doctor status and workload")
    doctors = list(session.scalars(select(Doctor).order_by(Doctor.full_name)))
    today = date.today()
    tomorrow = today + timedelta(days=1)
    day_start = datetime.combine(today, time.min)
    tomorrow_start = datetime.combine(tomorrow, time.min)
    day_after = datetime.combine(tomorrow + timedelta(days=1), time.min)
    day_names = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    for doctor in doctors:
        with st.expander(f"{doctor.full_name} · {doctor.doctor_code}"):
            account = session.get(User, doctor.user_id)
            st.write(f"**Approval:** {doctor.approval_status.value.title()} · **Account:** {account.account_status.value.title() if account else 'Unavailable'}")
            today_count = session.scalar(select(func.count(Appointment.id)).where(
                Appointment.doctor_id == doctor.id, Appointment.starts_at >= day_start,
                Appointment.starts_at < tomorrow_start, Appointment.status.notin_(("cancelled", "no_show")))) or 0
            tomorrow_count = session.scalar(select(func.count(Appointment.id)).where(
                Appointment.doctor_id == doctor.id, Appointment.starts_at >= tomorrow_start,
                Appointment.starts_at < day_after, Appointment.status.notin_(("cancelled", "no_show")))) or 0
            completed_count = session.scalar(select(func.count(Appointment.id)).where(
                Appointment.doctor_id == doctor.id, Appointment.status == "completed")) or 0
            a, b, c = st.columns(3)
            a.metric("Today’s appointments", today_count)
            b.metric("Tomorrow’s appointments", tomorrow_count)
            c.metric("Consultations completed", completed_count)
            workplaces = list(session.scalars(select(DoctorWorkplace).where(DoctorWorkplace.doctor_id == doctor.id)))
            if not workplaces:
                st.info("No hospital workplace is assigned.")
            for workplace in workplaces:
                facility = session.get(HealthcareFacility, workplace.facility_id)
                dept = session.get(Department, workplace.department_id) if workplace.department_id else None
                st.markdown(f"**{facility.name if facility else 'Hospital unavailable'}** · {dept.name if dept else 'Department not set'} · {'Active' if workplace.active and facility and facility.status == FacilityStatus.ACTIVE else 'Inactive'}")
                schedules = list(session.scalars(select(DoctorSchedule).where(
                    DoctorSchedule.doctor_id == doctor.id, DoctorSchedule.workplace_id == workplace.id,
                    DoctorSchedule.is_cancelled.is_(False), DoctorSchedule.on_leave.is_(False)
                ).order_by(DoctorSchedule.weekday, DoctorSchedule.start_minute)))
                if schedules:
                    for row in schedules:
                        start = time(row.start_minute // 60, row.start_minute % 60)
                        end = time(row.end_minute // 60, row.end_minute % 60)
                        st.caption(f"{day_names[row.weekday]} · {start:%H:%M}–{end:%H:%M} · capacity {row.appointments_per_hour}/hour")
                else:
                    st.caption("No weekly schedule published")
                attendance = session.scalar(select(DoctorAttendance).where(
                    DoctorAttendance.doctor_id == doctor.id,
                    DoctorAttendance.workplace_id == workplace.id
                ).order_by(DoctorAttendance.check_in_at.desc()).limit(1))
                if attendance:
                    checkout = attendance.check_out_at.strftime("%d %b %H:%M") if attendance.check_out_at else "Still checked in"
                    st.caption(f"Last attendance: checked in {attendance.check_in_at:%d %b %H:%M}; {checkout}")
            leave_rows = list(session.scalars(select(DoctorLeave).where(
                DoctorLeave.doctor_id == doctor.id,
                DoctorLeave.status.in_(("pending", "approved")),
                DoctorLeave.ends_at >= datetime.now()
            ).order_by(DoctorLeave.starts_at).limit(5)))
            st.markdown("**Upcoming or pending leave**")
            if not leave_rows:
                st.caption("None")
            for leave in leave_rows:
                st.caption(f"{leave.starts_at:%d %b %Y %H:%M}–{leave.ends_at:%d %b %Y %H:%M} · {leave.status.title()} · {leave.reason or ''}")


def _doctor_scheduling(session, admin):
    st.header("Management scheduling and leave")
    doctors=list(session.scalars(select(Doctor).where(Doctor.approval_status==ApprovalStatus.APPROVED).order_by(Doctor.full_name)))
    active_workplaces=[wp for wp in session.scalars(select(DoctorWorkplace).where(DoctorWorkplace.active.is_(True)))
                       if wp.facility and wp.facility.status==FacilityStatus.ACTIVE]
    if doctors and active_workplaces:
        d=st.selectbox("Doctor to schedule",doctors,format_func=lambda x:f"{x.full_name} · {x.doctor_code}",key="mgmt_sched_doctor")
        wp_opts=[wp for wp in active_workplaces if wp.doctor_id==d.id]
        if wp_opts:
            wp=st.selectbox("Assigned hospital",wp_opts,format_func=lambda x:x.facility.name,key="mgmt_sched_workplace")
            cancelled_schedules=list(session.scalars(select(DoctorSchedule).where(
                DoctorSchedule.doctor_id==d.id, DoctorSchedule.workplace_id==wp.id,
                DoctorSchedule.is_cancelled.is_(True)).order_by(DoctorSchedule.weekday,DoctorSchedule.start_minute)))
            if cancelled_schedules:
                with st.expander("Cancelled schedule history"):
                    weekday_names=["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"]
                    for item in cancelled_schedules:
                        end_label="24:00" if item.end_minute==1440 else f"{item.end_minute//60:02d}:{item.end_minute%60:02d}"
                        st.caption(f"{weekday_names[item.weekday]} · {item.start_minute//60:02d}:{item.start_minute%60:02d}–{end_label} · cancelled")
            with st.form(f"doctor_minimum_{d.id}"):
                minimum=st.number_input("Minimum appointments per hour",min_value=1,max_value=6,value=max(1,min(6,d.minimum_appointments_per_hour)))
                if st.form_submit_button("Save management minimum"):
                    d.minimum_appointments_per_hour=int(minimum)
                    for sched in session.scalars(select(DoctorSchedule).where(DoctorSchedule.doctor_id==d.id,DoctorSchedule.workplace_id==wp.id,DoctorSchedule.is_cancelled.is_(False))):
                        if sched.appointments_per_hour<minimum: sched.appointments_per_hour=int(minimum); sched.slot_duration_minutes=60//int(minimum)
                    for exception in session.scalars(select(DoctorScheduleException).where(DoctorScheduleException.doctor_id==d.id,DoctorScheduleException.workplace_id==wp.id,DoctorScheduleException.is_available.is_(True),DoctorScheduleException.schedule_date>=date.today())):
                        if exception.appointments_per_hour<minimum: exception.appointments_per_hour=int(minimum); exception.slot_duration_minutes=60//int(minimum)
                    st.rerun()
            days=st.multiselect("Working days",[0,1,2,3,4,5,6],format_func=lambda x:["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"][x],key=f"mgmt_days_{d.id}_{wp.id}")
            c1,c2=st.columns(2)
            start=c1.time_input("Work starts",value=time(9,0),key=f"mgmt_start_{d.id}_{wp.id}")
            finish=c2.time_input("Work ends",value=time(17,0),key=f"mgmt_end_{d.id}_{wp.id}")
            rate=st.selectbox("Starting capacity per hour",list(range(max(1,d.minimum_appointments_per_hour),7)),key=f"mgmt_rate_{d.id}_{wp.id}")
            if st.button("Publish weekly schedule",key=f"mgmt_publish_{d.id}_{wp.id}"):
                try:
                    dir_svc.admin_replace_weekly_schedules(session,admin,d.id,wp.id,days,start.hour*60+start.minute,finish.hour*60+finish.minute,rate)
                    st.success("Published schedule."); st.rerun()
                except HMSError as exc: st.error(str(exc))
    pending=list(session.scalars(select(DoctorLeave).where(DoctorLeave.status=="pending").order_by(DoctorLeave.starts_at)))
    if doctors and active_workplaces:
        st.subheader("Date-specific schedule")
        selected_doc=st.selectbox("Doctor for date override",doctors,format_func=lambda x:x.full_name,key="sched_exception_doc")
        choices=[x for x in active_workplaces if x.doctor_id==selected_doc.id]
        if choices:
            selected_wp=st.selectbox("Hospital for date override",choices,format_func=lambda x:x.facility.name,key="sched_exception_wp")
            with st.form(f"admin_date_schedule_{selected_doc.id}_{selected_wp.id}"):
                override_date=st.date_input("Date",value=date.today()+timedelta(days=1))
                available=st.radio("Schedule for date",["Use working hours","Mark unavailable"],horizontal=True)=="Use working hours"
                c1,c2=st.columns(2)
                from_time=c1.time_input("Start",value=time(9,0)); to_time=c2.time_input("End",value=time(17,0))
                rate=st.selectbox("Appointments per hour",list(range(max(1,selected_doc.minimum_appointments_per_hour),7)))
                note=st.text_input("Management note")
                if st.form_submit_button("Save date schedule"):
                    try:
                        dir_svc.admin_set_schedule_exception(session,admin,selected_doc.id,selected_wp.id,override_date,
                            available=available,start_minute=from_time.hour*60+from_time.minute,end_minute=to_time.hour*60+to_time.minute,
                            appointments_per_hour=rate,note=note)
                        st.success("Date schedule updated."); st.rerun()
                    except HMSError as exc: st.error(str(exc))
    st.subheader("Leave requests")
    if not pending: st.caption("No leave requests are waiting for review.")
    for leave in pending:
        doctor=session.get(Doctor,leave.doctor_id)
        st.write(f"{doctor.full_name if doctor else 'Doctor'} · {leave.starts_at:%Y-%m-%d %H:%M} to {leave.ends_at:%Y-%m-%d %H:%M} · {leave.reason or 'No reason provided'}")
        note=st.text_input("Decision note",key=f"leave_decision_note_{leave.id}")
        left,right=st.columns(2)
        if left.button("Approve leave",key=f"leave_yes_{leave.id}"):
            try: ops_svc.review_doctor_leave(session,admin,leave.id,True,note); st.success("Leave approved; overlapping appointments are flagged and patients notified."); st.rerun()
            except HMSError as exc: st.error(str(exc))
        if right.button("Reject leave",key=f"leave_no_{leave.id}"):
            ops_svc.review_doctor_leave(session,admin,leave.id,False,note); st.rerun()
    st.subheader("Ward-round visits")
    admissions=list(session.scalars(select(Admission).where(Admission.status=="admitted")))
    if admissions and doctors:
        with st.form("ward_round_schedule"):
            adm=st.selectbox("Patient admission",admissions,format_func=lambda a:f"{session.get(Patient,a.patient_id).patient_code} · admission #{a.id}")
            doc=st.selectbox("Visiting doctor",doctors,format_func=lambda x:x.full_name)
            visit_date=st.date_input("Visit date",value=date.today()+timedelta(days=1))
            visit_time=st.time_input("Visit time",value=time(9,0))
            length=st.selectbox("Visit length in minutes",[10,15,20,30,45,60],index=1)
            note=st.text_input("Visit note")
            if st.form_submit_button("Schedule bedside visit"):
                try: ops_svc.add_ward_round_visit(session,admin,adm.id,doc.id,datetime.combine(visit_date,visit_time),length,note); st.success("Ward-round visit added to the doctor's calendar."); st.rerun()
                except HMSError as exc: st.error(str(exc))

    st.subheader("Capacity monitoring · next 7 days")
    week_start=datetime.combine(date.today(),time.min); week_end=week_start+timedelta(days=7)
    for doc in doctors:
        rows=list(session.scalars(select(DoctorSchedule).where(DoctorSchedule.doctor_id==doc.id,DoctorSchedule.is_cancelled.is_(False))))
        if rows:
            booked=session.scalar(select(func.count(Appointment.id)).where(Appointment.doctor_id==doc.id,Appointment.starts_at>=week_start,Appointment.starts_at<week_end,Appointment.status.notin_(["cancelled","no_show"]))) or 0
            configured=max(r.appointments_per_hour for r in rows)
            st.caption(f"{doc.full_name} · management minimum {doc.minimum_appointments_per_hour}/hour · configured {configured}/hour · {booked} booked appointments")


def _patient_identity(session, admin):
    st.subheader("Patient identity review")
    st.info("This is a manual review record only. The app does not check identity documents or block patient use based on this status. Follow the hospital's approved registration procedure and record only a minimal review note.")
    patients = list(session.scalars(select(Patient).order_by(Patient.id)))
    for patient in patients:
        account = session.get(User, patient.user_id)
        st.write(f"{patient.patient_code} · {patient.full_name} · {account.email if account else 'no account'} · identity: {patient.identity_status}")
        if patient.identity_reviewed_at:
            reviewer = session.get(User, patient.identity_reviewed_by) if patient.identity_reviewed_by else None
            st.caption(f"Reviewed {patient.identity_reviewed_at:%Y-%m-%d %H:%M} UTC by {reviewer.email if reviewer else 'administrator'} · {patient.identity_review_note or 'No note'}")
        if patient.identity_status == "pending":
            note = st.text_input("Review note", key=f"identity_note_{patient.id}")
            c1, c2 = st.columns(2)
            if c1.button("Mark identity verified", key=f"identity_verify_{patient.id}"):
                review_patient_identity(session, admin, patient.id, "verified", note)
                st.rerun()
            if c2.button("Reject identity", key=f"identity_reject_{patient.id}"):
                review_patient_identity(session, admin, patient.id, "rejected", note)
                st.rerun()
    st.subheader("Flag a possible duplicate")
    if len(patients) >= 2:
        options = {f"{p.patient_code} · {p.full_name}": p.id for p in patients}
        labels = list(options)
        with st.form("flag_patient_duplicate"):
            first = st.selectbox("Patient record A", labels)
            second = st.selectbox("Patient record B", labels, index=1)
            rationale = st.text_input("Reason for review")
            submitted = st.form_submit_button("Flag for review")
        if submitted:
            try:
                flag_possible_duplicate(session, admin, options[first], options[second], rationale)
                st.success("Possible duplicate flagged for review; no records were merged.")
                st.rerun()
            except HMSError as exc:
                st.error(str(exc))
    pending = list(session.scalars(select(PatientDuplicateReview).where(PatientDuplicateReview.status == "pending")))
    if pending:
        st.subheader("Duplicate review queue")
        for row in pending:
            left, right = session.get(Patient, row.patient_id), session.get(Patient, row.candidate_patient_id)
            st.write(f"{left.patient_code} · {left.full_name} ↔ {right.patient_code} · {right.full_name}")
            st.caption(row.rationale)
            note = st.text_input("Review note", key=f"dup_note_{row.id}")
            a, b = st.columns(2)
            if a.button("Confirm possible duplicate", key=f"dup_yes_{row.id}"):
                resolve_duplicate_review(session, admin, row.id, True, note)
                st.rerun()
            if b.button("Mark as different patients", key=f"dup_no_{row.id}"):
                resolve_duplicate_review(session, admin, row.id, False, note)
                st.rerun()
    st.info("Patient merge is not enabled. Records and dependent clinical history remain separate pending a separately tested, transactional merge workflow.")
def _accounts(session, user):
    st.subheader("Create nurse account")
    st.caption("Share the temporary credential securely and ask the nurse to change it after first sign in.")
    with st.form("create_nurse"):
        name = st.text_input("Nurse name")
        email = st.text_input("Work email")
        department = st.text_input("Department")
        temp_password = st.text_input("Temporary password", type="password")
        if st.form_submit_button("Create nurse account"):
            try:
                nurse = create_nurse(session, user, email, name, temp_password, department)
                st.success(f"Created nurse account for {nurse.full_name}.")
            except HMSError as exc:
                st.error(str(exc))
    for u in session.scalars(select(User).where(User.role != Role.ADMIN)):
        st.write(f"{u.email} role={u.role.value} status={u.account_status.value}")
        if u.account_status != AccountStatus.SUSPENDED and st.button("Suspend", key=f"su{u.id}"):
            set_account_status(session, user, u.id, AccountStatus.SUSPENDED)
            st.rerun()
        if u.account_status == AccountStatus.SUSPENDED and st.button("Reactivate", key=f"ac{u.id}"):
            set_account_status(session, user, u.id, AccountStatus.ACTIVE)
            st.rerun()
    st.subheader("Assign nurse to patient")
    nurses = list(session.scalars(select(User).where(User.role == Role.NURSE, User.account_status == AccountStatus.ACTIVE)))
    patients = list(session.scalars(select(Patient)))
    if nurses and patients:
        nurse_map = {n.email: n.id for n in nurses}
        patient_map = {f"{p.full_name} · {p.patient_code}": p.id for p in patients}
        with st.form("assign_nurse"):
            nurse_email = st.selectbox("Nurse", list(nurse_map))
            patient_label = st.selectbox("Patient", list(patient_map))
            if st.form_submit_button("Assign patient"):
                try:
                    assign_patient(session, user, nurse_map[nurse_email], patient_map[patient_label])
                    st.success("Nurse assignment saved.")
                except HMSError as exc:
                    st.error(str(exc))
    else:
        st.info("Create a nurse account and register a patient before assigning care.")
    st.subheader("Assign nurses to doctor appointment queues")
    st.caption("Only nurses assigned here can see and update that doctor’s shared appointment queue. Patient assignments below still control patient observations and inpatient care.")
    active_nurses = list(session.scalars(select(User).where(
        User.role == Role.NURSE, User.account_status == AccountStatus.ACTIVE).order_by(User.email)))
    approved_doctors = list(session.scalars(select(Doctor).where(
        Doctor.approval_status == ApprovalStatus.APPROVED).order_by(Doctor.full_name)))
    if active_nurses and approved_doctors:
        nurse_map = {n.email: n.id for n in active_nurses}
        with st.form("assign_nurse_doctor_queue"):
            queue_nurse = st.selectbox("Nurse for doctor queue", list(nurse_map))
            queue_doctor = st.selectbox("Doctor appointment queue", approved_doctors,
                format_func=lambda row: f"{row.full_name} · {row.doctor_code}")
            if st.form_submit_button("Assign nurse to doctor"):
                try:
                    existing = session.scalar(select(DoctorNurseAssignment.id).where(
                        DoctorNurseAssignment.nurse_user_id == nurse_map[queue_nurse],
                        DoctorNurseAssignment.doctor_id == queue_doctor.id,
                        DoctorNurseAssignment.active.is_(True)))
                    if existing:
                        st.info("This nurse is already assigned to that doctor’s queue.")
                    else:
                        assign_nurse_to_doctor(session, user, queue_doctor.id, nurse_map[queue_nurse])
                        st.success("Nurse assigned to the doctor’s appointment queue.")
                        st.rerun()
                except HMSError as exc:
                    st.error(str(exc))
    for queue_assignment in session.scalars(select(DoctorNurseAssignment).order_by(
            DoctorNurseAssignment.active.desc(), DoctorNurseAssignment.created_at.desc())):
        nurse_user = session.get(User, queue_assignment.nurse_user_id)
        doctor = session.get(Doctor, queue_assignment.doctor_id)
        if nurse_user and doctor:
            status = "active" if queue_assignment.active else "inactive"
            st.write(f"{nurse_user.email} → {doctor.full_name} · appointment queue {status}")
            label = "Remove from queue" if queue_assignment.active else "Restore queue access"
            if st.button(label, key=f"nurse_doc_toggle_{queue_assignment.id}"):
                set_nurse_doctor_assignment_active(session, user, queue_assignment.id,
                                                   not queue_assignment.active)
                st.rerun()
    assignments = list(session.scalars(select(NurseAssignment).where(NurseAssignment.active.is_(True))))
    if assignments:
        st.subheader("Create nursing task")
        task_types = list_task_types(session)
        if not task_types:
            st.info("Add a configurable task type under Nursing task types before assigning tasks.")
        assignment_map = {}
        for assignment in assignments:
            nurse = session.get(User, assignment.nurse_user_id)
            patient = session.get(Patient, assignment.patient_id)
            if nurse and patient:
                assignment_map[f"{nurse.email} → {patient.full_name} ({patient.patient_code})"] = (nurse.id, patient.id)
        if assignment_map and task_types:
            with st.form("new_nursing_task"):
                chosen_assignment = st.selectbox("Assigned nurse and patient", list(assignment_map))
                task_type = st.selectbox("Task type", task_types, format_func=lambda row: f"{row.category} · {row.name}")
                category = task_type.category
                st.caption(f"Category: {category.replace('_', ' ').title()}")
                title = st.text_input("Task")
                instructions = st.text_area("Instructions")
                priority = st.selectbox("Priority", ["low", "normal", "high", "critical"])
                ordering_doctors = list(session.scalars(select(Doctor).where(Doctor.approval_status == ApprovalStatus.APPROVED)))
                ordering_doctor = st.selectbox("Ordering doctor (optional)", [None, *ordering_doctors],
                                               format_func=lambda row: "Not specified" if row is None else row.full_name)
                has_due = st.checkbox("Set due date and time", value=True)
                due_date = st.date_input("Due date", value=date.today() + timedelta(days=1))
                due_time = st.time_input("Due time", value=time(9, 0))
                if st.form_submit_button("Assign task"):
                    try:
                        nurse_id, patient_id = assignment_map[chosen_assignment]
                        due_at = datetime.combine(due_date, due_time) if has_due else None
                        create_task(session, user, nurse_id, patient_id, title, instructions, priority,
                                    due_at, category=category, task_type_id=task_type.id,
                                    ordering_doctor_id=ordering_doctor.id if ordering_doctor else None)
                        st.success("Nursing task assigned.")
                    except HMSError as exc:
                        st.error(str(exc))


def _nursing_task_types(session, user):
    st.subheader("Configurable nursing task types")
    st.caption("Task types are reusable labels. Create a patient-specific task separately under Accounts or in the Doctor portal; the type does not perform or record care by itself.")
    with st.form("add_nursing_task_type"):
        category = st.selectbox("Category", sorted(NURSING_TASK_CATEGORIES))
        name = st.text_input("Task type name")
        submitted = st.form_submit_button("Add task type")
    if submitted:
        try:
            add_task_type(session, user, category, name)
            if not mutation_feedback(session, "Task type"):
                st.rerun()
        except HMSError as exc:
            st.error(str(exc))
    st.subheader("Configured task types")
    for item in list_task_types(session, active_only=False):
        st.write(f"{item.category.replace('_', ' ').title()} · {item.name} · {'Active' if item.active else 'Inactive'}")
        if item.active and st.button("Deactivate", key=f"task_type_off_{item.id}"):
            set_task_type_active(session, user, item.id, False)
            st.rerun()
        elif not item.active and st.button("Reactivate", key=f"task_type_on_{item.id}"):
            set_task_type_active(session, user, item.id, True)
            st.rerun()


def _specs(session, user):
    for s in session.scalars(select(Specialization)):
        st.write(f"{s.code}: {s.name}")
    code = st.text_input("Code")
    name = st.text_input("Name")
    if st.button("Add specialization"):
        try:
            dir_svc.admin_add_specialization(session, user, code, name)
            if not mutation_feedback(session, "Specialization"):
                st.rerun()
        except HMSError as exc:
            st.error(str(exc))


def _emergency(session, user):
    st.warning("If no administrator is available, follow local emergency procedures outside this application.")
    last_approved = st.session_state.get("last_emergency_grant_approved")
    if last_approved:
        st.success(f"Approved emergency grant ID {last_approved['id']} for {last_approved['doctor']} · {last_approved['patient']}; expires {last_approved['expires_at']} UTC.")
    for req in session.scalars(select(EmergencyAccessRequest).where(EmergencyAccessRequest.status == RequestStatus.PENDING)):
        st.write(f"Request #{req.id} · doctor={req.doctor_id} · patient={req.patient_id} · urgency={req.urgency.value}")
        st.write(req.reason)
        requested_labels = []
        if req.requested_scope.get("profile"):
            requested_labels.append("patient profile")
        if req.requested_scope.get("all_reports") or req.requested_scope.get("report_ids"):
            requested_labels.append("reports")
        if req.requested_scope.get("all_observations") or req.requested_scope.get("observation_ids"):
            requested_labels.append("observations")
        st.caption("Requested scope: " + (", ".join(requested_labels) or "none"))
        hours = st.number_input("Grant hours (Standard: 6h)", 1, 72, 6, key=f"eh{req.id}")
        reason = st.text_input("Decision note", key=f"en{req.id}")
        requested = req.requested_scope
        profile = st.checkbox("Approve profile access", value=False, disabled=not requested.get("profile", False), key=f"ep{req.id}")
        all_reports = st.checkbox("Approve all reports", value=False, disabled=not requested.get("all_reports", False), key=f"ea{req.id}")
        wanted_reports = set(requested.get("report_ids", []))
        report_query = select(MedicalReport).where(MedicalReport.patient_id == req.patient_id)
        if not requested.get("all_reports"):
            report_query = report_query.where(MedicalReport.id.in_(wanted_reports or {-1}))
        reports = list(session.scalars(report_query))
        report_options = {f"{row.report_code} ({row.report_type})": row.id for row in reports}
        st.caption("You may approve a narrower set than the doctor requested. Restricted or highly restricted records still require their separate record-level permission.")
        chosen_reports = st.multiselect("Approve selected reports", list(report_options), key=f"ers{req.id}")
        wanted_observations = set(requested.get("observation_ids", []))
        all_observations = st.checkbox("Approve all observations", value=False,
                                       disabled=not requested.get("all_observations", False),
                                       key=f"eao{req.id}")
        observation_query = select(PatientObservation).where(PatientObservation.patient_id == req.patient_id)
        if not requested.get("all_observations"):
            observation_query = observation_query.where(PatientObservation.id.in_(wanted_observations or {-1}))
        observations = list(session.scalars(observation_query))
        chosen_observations = st.multiselect("Approve selected observations", observations,
            format_func=lambda row: f"Observation {row.id} ({row.measurement_at:%Y-%m-%d})", key=f"eos{req.id}")
        grant_col, reject_col = st.columns(2)
        if grant_col.button("Grant scoped access", key=f"eg{req.id}"):
            try:
                scope = {"profile": profile, "all_reports": all_reports,
                         "report_ids": [report_options[name] for name in chosen_reports],
                         "all_observations": all_observations,
                         "observation_ids": [row.id for row in chosen_observations]}
                access_svc.review_emergency_request(session, user, req.id, approve=True, hours=int(hours),
                                                    approved_scope=scope, reason=reason)
                grant = session.scalar(select(EmergencyAccessGrant).where(EmergencyAccessGrant.request_id == req.id))
                if grant:
                    doctor = session.get(Doctor, grant.doctor_id)
                    patient = session.get(Patient, grant.patient_id)
                    st.session_state["last_emergency_grant_approved"] = {
                        "id": grant.id,
                        "doctor": doctor.full_name if doctor else f"Doctor #{grant.doctor_id}",
                        "patient": patient.patient_code if patient else f"Patient #{grant.patient_id}",
                        "expires_at": grant.expires_at.strftime("%Y-%m-%d %H:%M"),
                    }
                st.rerun()
            except HMSError as exc:
                st.error(str(exc))
        if reject_col.button("Reject request", key=f"er{req.id}"):
            try:
                access_svc.review_emergency_request(session, user, req.id, approve=False, reason=reason)
                st.success("Emergency request rejected.")
                st.rerun()
            except HMSError as exc:
                st.error(str(exc))

    st.subheader("Post-Access Emergency Governance & Administrative Sign-off")
    pending_post = access_svc.list_pending_emergency_post_reviews(session, user)
    if not pending_post:
        st.info("No completed emergency grants are currently pending post-access review.")
    for g in pending_post:
        with st.expander(f"Review Grant #{g.id} (Doctor #{g.doctor_id} -> Patient #{g.patient_id})"):
            st.write(f"Granted at: {g.granted_at} | Expires at: {g.expires_at} | Reason: {g.decision_reason}")
            st.caption(f"Grant ID: {g.id} · post-review status: {g.post_review_status or 'pending'}")
            approved_scope = g.approved_scope or {}
            approved_items = []
            if approved_scope.get("profile"):
                approved_items.append("patient profile")
            if approved_scope.get("all_reports"):
                approved_items.append("all reports")
            elif approved_scope.get("report_ids"):
                codes = list(session.scalars(select(MedicalReport.report_code).where(
                    MedicalReport.id.in_(approved_scope["report_ids"]))))
                approved_items.append("reports: " + ", ".join(codes))
            if approved_scope.get("all_observations"):
                approved_items.append("all observations")
            elif approved_scope.get("observation_ids"):
                approved_items.append(f"{len(approved_scope['observation_ids'])} selected observation(s)")
            st.caption("Approved scope: " + ("; ".join(approved_items) or "none"))
            disclosures = list(session.scalars(select(EmergencyDisclosure).where(EmergencyDisclosure.grant_id == g.id)))
            st.write(f"**Disclosed Entities ({len(disclosures)}):**")
            for disc in disclosures:
                st.caption(f"- {disc.created_at}: Disclosed {disc.entity_type} #{disc.entity_id}")
            justified = st.radio("Clinically justified?", ["Yes", "No"], key=f"just_{g.id}") == "Yes"
            gov_notes = st.text_area("Governance Review Notes / Clinical Justification", key=f"gnotes_{g.id}")
            corr_act = st.checkbox("Corrective action required", key=f"corr_{g.id}")
            if st.button("Submit Post-Access Governance Sign-off", key=f"sub_post_{g.id}"):
                if not gov_notes.strip():
                    st.error("Please provide review notes before submitting sign-off.")
                else:
                    access_svc.submit_emergency_post_review(
                        session, user, g.id, is_justified=justified,
                        governance_notes=gov_notes, corrective_action_required=corr_act,
                    )
                    st.success("Post-access review submitted.")
                    st.rerun()

    st.subheader("Record an in-system report disclosure")
    st.caption("This creates an audit entry under an active emergency grant; it does not transfer data to another hospital.")
    active_grants = list(session.scalars(select(EmergencyAccessGrant).where(
        EmergencyAccessGrant.revoked_at.is_(None), EmergencyAccessGrant.expires_at > datetime.utcnow()
    ).order_by(EmergencyAccessGrant.granted_at.desc())))
    if not active_grants:
        st.info("No active emergency grants are available to record a report disclosure.")
    else:
        grant_options = {
            f"Grant {grant.id} · Doctor #{grant.doctor_id} · Patient #{grant.patient_id} · expires {grant.expires_at:%Y-%m-%d %H:%M}": grant
            for grant in active_grants
        }
        selected_grant = st.selectbox("Approved grant", list(grant_options), key="disclosure_grant")
        grant = grant_options[selected_grant]
        scope = grant.approved_scope or {}
        report_query = select(MedicalReport).where(MedicalReport.patient_id == grant.patient_id)
        if not scope.get("all_reports", False):
            permitted_ids = scope.get("report_ids", [])
            report_query = report_query.where(MedicalReport.id.in_(permitted_ids or {-1}))
        reports = list(session.scalars(report_query.order_by(MedicalReport.uploaded_at.desc())))
        report_options = {f"{report.report_code} · {report.report_type} · {report.original_filename}": report
                         for report in reports}
        if not report_options:
            st.info("This grant does not include any reports.")
        else:
            selected_report = st.selectbox("Report within approved scope", list(report_options), key="disclosure_report")
            if st.button("Record disclosure", key="record_emergency_disclosure"):
                try:
                    access_svc.disclose_emergency_report(session, user, grant.id, report_options[selected_report].id)
                    st.success(f"Disclosure of {report_options[selected_report].report_code} recorded under Grant {grant.id}.")
                    st.rerun()
                except HMSError as exc:
                    st.error(str(exc))


def _operations_calendar(session, admin):
    st.subheader("Appointment calendar")
    st.caption("View booked appointments and assign existing consultation rooms. Create hospitals, departments, rooms, wards, and beds in Facilities; manage doctor hours and leave requests in Doctors.")
    mode=st.selectbox("Calendar range",["Daily","Weekly","Monthly"])
    selected=st.date_input("Calendar date",value=date.today())
    if mode=="Daily": start_date,end_date=selected,selected+timedelta(days=1)
    elif mode=="Weekly": start_date=selected-timedelta(days=selected.weekday()); end_date=start_date+timedelta(days=7)
    else:
        start_date=selected.replace(day=1); end_date=(start_date.replace(day=28)+timedelta(days=4)).replace(day=1)
    appointments=ops_svc.calendar_appointments(session,admin,datetime.combine(start_date,time.min),datetime.combine(end_date,time.min))
    rooms=[r for r in session.scalars(select(FacilityRoom).where(FacilityRoom.active.is_(True)))
           if (fac:=session.get(HealthcareFacility,r.facility_id)) and fac.status==FacilityStatus.ACTIVE]
    if not appointments: st.info("No appointments in this period.")
    for visit_day, day_rows in appointment_day_groups(appointments):
      st.markdown(f"### {visit_day:%A, %d %B %Y}")
      for appointment in day_rows:
        patient=session.get(Patient,appointment.patient_id); doctor=session.get(Doctor,appointment.doctor_id)
        room=session.get(FacilityRoom,appointment.room_id) if appointment.room_id else None
        attention=" · Patient change needed" if appointment.needs_reschedule else ""
        st.write(f"{appointment.starts_at:%a %Y-%m-%d %H:%M} · {patient.patient_code if patient else 'Patient'} · {doctor.full_name if doctor else 'Doctor'} · {appointment.status} · Room: {room.name if room else 'Unassigned'}{attention}")
        if appointment.status not in {"cancelled","no_show"} and rooms:
            opts=[None,*[r for r in rooms if not doctor or session.scalar(select(DoctorWorkplace.id).where(DoctorWorkplace.doctor_id==doctor.id,DoctorWorkplace.facility_id==r.facility_id,DoctorWorkplace.active.is_(True)))]]
            chosen=st.selectbox("Consultation room",opts,index=opts.index(room) if room in opts else 0,
                format_func=lambda row:"Unassigned" if row is None else row.name,key=f"room_appt_{appointment.id}")
            if st.button("Save room",key=f"room_save_{appointment.id}"):
                try: ops_svc.assign_appointment_room(session,admin,appointment.id,chosen.id if chosen else None); st.success("Room allocation saved."); st.rerun()
                except HMSError as exc: st.error(str(exc))


def _admissions(session, admin):
    st.subheader("Admissions")
    st.caption("Create and manage wards and beds in Facilities. Select from the configured beds here when admitting or transferring a patient.")
    wards=list(session.scalars(select(Ward).where(Ward.active.is_(True))))
    beds=[b for b in session.scalars(select(Bed).where(Bed.active.is_(True)))
          if (ward:=session.get(Ward,b.ward_id)) and (fac:=session.get(HealthcareFacility,ward.facility_id)) and fac.status==FacilityStatus.ACTIVE]
    patients = list(session.scalars(select(Patient)))
    doctors = list(session.scalars(select(Doctor).where(Doctor.approval_status == ApprovalStatus.APPROVED)))
    if beds and patients:
        pmap = {f"{p.full_name} · {p.patient_code}": p.id for p in patients}
        occupied = set(session.scalars(select(Admission.bed_id).where(Admission.status == "admitted")))
        available = [b for b in beds if b.id not in occupied]
        if available:
            bmap = {f"Bed {b.name} · ward #{b.ward_id}": b.id for b in available}
            dmap = {"Not assigned": None, **{d.full_name: d.id for d in doctors}}
            with st.form("admit_patient_form"):
                pname = st.selectbox("Patient", list(pmap))
                bed_label = st.selectbox("Available bed", list(bmap))
                dname = st.selectbox("Treating doctor", list(dmap))
                reason = st.text_area("Admission reason")
                if st.form_submit_button("Admit patient"):
                    try:
                        ops_svc.admit_patient(session, admin, pmap[pname], bmap[bed_label], reason, dmap[dname])
                        st.success("Patient admitted.")
                        st.rerun()
                    except HMSError as exc:
                        st.error(str(exc))
        else:
            st.info("No beds are currently available.")
    active = list(session.scalars(select(Admission).where(Admission.status == "admitted")))
    st.subheader("Active admissions")
    for row in active:
        patient, bed = session.get(Patient, row.patient_id), session.get(Bed, row.bed_id)
        ward = session.get(Ward, bed.ward_id) if bed else None
        st.write(f"{patient.patient_code if patient else 'Patient'} · {patient.full_name if patient else ''} · {ward.name if ward else ''} / {bed.name if bed else ''} · since {row.admitted_at:%Y-%m-%d %H:%M}")
        with st.expander(f"Manage admission #{row.id}"):
            move_beds = [b for b in beds if b.id != row.bed_id and b.id not in occupied]
            if move_beds:
                dest = st.selectbox("Transfer to bed", move_beds, format_func=lambda b: f"{b.name} · ward #{b.ward_id}", key=f"move_bed_{row.id}")
                note = st.text_input("Transfer note", key=f"move_note_{row.id}")
                if st.button("Transfer bed", key=f"move_{row.id}"):
                    try:
                        ops_svc.transfer_bed(session, admin, row.id, dest.id, note)
                        st.rerun()
                    except HMSError as exc:
                        st.error(str(exc))
            summary = st.text_area("Discharge summary", key=f"discharge_note_{row.id}")
            if st.button("Discharge patient", key=f"discharge_{row.id}"):
                try:
                    ops_svc.discharge_patient(session, admin, row.id, summary)
                    st.success("Patient discharged with a recorded summary.")
                    st.rerun()
                except HMSError as exc:
                    st.error(str(exc))
    st.subheader("Admission and transfer history")
    for hist in session.scalars(select(AdmissionHistory).order_by(AdmissionHistory.created_at.desc()).limit(100)):
        st.caption(f"Admission #{hist.admission_id} · {hist.action} · {hist.created_at:%Y-%m-%d %H:%M} · {hist.note or ''}")


def _diagnostics(session, admin, settings):
    st.subheader("Laboratory and imaging services")
    with st.form("diagnostic_service_form"):
        code = st.text_input("Service code")
        name = st.text_input("Service name")
        kind = st.selectbox("Type", ["laboratory", "imaging"])
        requires_referral = st.checkbox("Require doctor referral")
        if st.form_submit_button("Add diagnostic service"):
            try:
                ops_svc.create_diagnostic_service(session, admin, code, name, kind, requires_referral)
                if not mutation_feedback(session, "Diagnostic service"):
                    st.rerun()
            except HMSError as exc:
                st.error(str(exc))
    services = list(session.scalars(select(DiagnosticService).where(DiagnosticService.active.is_(True))))
    if services:
        smap = {f"{s.code} · {s.name} ({s.service_type})": s.id for s in services}
        with st.form("diagnostic_slot_form"):
            sname = st.selectbox("Service", list(smap))
            slot_date = st.date_input("Slot date", value=date.today() + timedelta(days=1))
            slot_time = st.time_input("Slot time", value=time(9, 0))
            capacity = st.number_input("Capacity", min_value=1, max_value=100, value=1)
            if st.form_submit_button("Add available slot"):
                try:
                    ops_svc.create_diagnostic_slot(session, admin, smap[sname], datetime.combine(slot_date, slot_time), int(capacity))
                    st.success("Diagnostic slot added.")
                    st.rerun()
                except HMSError as exc:
                    st.error(str(exc))
    bookings = list(session.scalars(select(DiagnosticBooking).where(
        DiagnosticBooking.status != "cancelled"
    ).order_by(DiagnosticBooking.starts_at.desc()).limit(100)))
    st.subheader("Laboratory check-in and result entry")
    st.caption("Prototype workflow only: check in the patient, mark the test in progress, complete it, then upload/enter the result. No external laboratory integration is connected.")
    allowed_next = {
        "booked": ["checked_in", "cancelled"],
        "checked_in": ["in_progress", "cancelled"],
        "in_progress": ["completed", "cancelled"],
        "completed": [],
        "result_uploaded": [],
    }
    for booking in bookings:
        service = session.get(DiagnosticService, booking.service_id)
        patient = session.get(Patient, booking.patient_id)
        result = session.scalar(select(DiagnosticResult).where(DiagnosticResult.booking_id == booking.id))
        with st.expander(f"#{booking.id} · {service.name if service else 'Service'} · {patient.patient_code if patient else 'Patient'} · {booking.starts_at:%Y-%m-%d %H:%M} · {booking.status}"):
            for next_status in allowed_next.get(booking.status, []):
                label = {"checked_in": "Check in", "in_progress": "Start test",
                         "completed": "Mark completed", "cancelled": "Cancel booking"}[next_status]
                if st.button(label, key=f"diag_state_{booking.id}_{next_status}"):
                    try:
                        diagnostic_svc.update_booking_status(session, admin, booking.id, next_status)
                        st.rerun()
                    except HMSError as exc:
                        st.error(str(exc))
            if booking.status not in {"completed", "result_uploaded"} or not service:
                continue
            if result:
                st.caption(f"Existing result #{result.id} · versioned correction will retain previous entries · status {result.status}")
                for version in session.scalars(select(DiagnosticResultVersion).where(
                    DiagnosticResultVersion.result_id == result.id
                ).order_by(DiagnosticResultVersion.version_number.desc())):
                    st.caption(f"Version {version.version_number} · {version.created_at} · {version.edit_note or ''}")
            with st.form(f"diagnostic_result_form_{booking.id}"):
                test_date = st.date_input("Test date", value=(result.test_date if result and result.test_date else booking.starts_at.date()),
                                          key=f"diag_test_date_{booking.id}")
                image_file = None
                readings = None
                result_text = None
                if service.service_type == "imaging":
                    is_brain_mri = "brain" in f"{service.code} {service.name}".lower() or "mri" in f"{service.code} {service.name}".lower()
                    is_lung_xray = any(term in f"{service.code} {service.name}".lower() for term in ("lung", "chest", "x-ray", "xray"))
                    if is_brain_mri:
                        st.caption("Brain MRI analyzer accepts PNG/JPEG scan images only. A basic screen blocks obvious color photos or non-scan layouts; it cannot reliably identify every image modality.")
                    elif is_lung_xray:
                        st.caption("Lung X-ray analyzer accepts PNG/JPEG scan images only. A basic screen blocks obvious color photos or unsuitable images; it cannot reliably identify every image modality.")
                    image_types = ["png", "jpg", "jpeg"] if (is_brain_mri or is_lung_xray) else ["png", "jpg", "jpeg", "tif", "tiff", "webp"]
                    image_prompt = "Upload brain MRI scan image" if is_brain_mri else "Upload chest X-ray image" if is_lung_xray else "Upload diagnostic image"
                    image_file = st.file_uploader(image_prompt, type=image_types,
                                                  key=f"diag_image_{booking.id}")
                    result_text = st.text_area("Optional technical note", key=f"diag_image_note_{booking.id}")
                elif "diabet" in f"{service.code} {service.name}".lower():
                    st.caption("Enter the test readings and verify the remaining features used by the supplied diabetes notebook. Missing values are not imputed.")
                    hba1c = st.number_input("HbA1c (%)", min_value=0.0, max_value=30.0, value=0.0, key=f"diag_hba1c_{booking.id}")
                    glucose_unit = st.selectbox("Blood glucose unit", ["mg/dL", "mmol/L"], key=f"diag_glucose_unit_{booking.id}")
                    glucose = st.number_input(f"Blood glucose ({glucose_unit})", min_value=0.0, max_value=1000.0,
                                              value=0.0, key=f"diag_glucose_{booking.id}")
                    person_age = None
                    if patient and patient.date_of_birth:
                        dob = patient.date_of_birth
                        person_age = max(0, test_date.year - dob.year - ((test_date.month, test_date.day) < (dob.month, dob.day)))
                    age = st.number_input("Age in years", min_value=0, max_value=120, value=int(person_age or 0), key=f"diag_age_{booking.id}")
                    sex_value = (patient.sex or "").strip().title() if patient else ""
                    gender_options = ["Not recorded", "Female", "Male", "Other"]
                    gender_index = gender_options.index(sex_value) if sex_value in gender_options else 0
                    gender = st.selectbox("Gender (training categories)", gender_options, index=gender_index, key=f"diag_gender_{booking.id}")
                    bmi = st.number_input("BMI", min_value=0.0, max_value=150.0, value=0.0, key=f"diag_bmi_{booking.id}")
                    htn = st.selectbox("Hypertension (verified)", ["Not recorded", "No", "Yes"], key=f"diag_htn_{booking.id}")
                    heart = st.selectbox("Heart disease (verified)", ["Not recorded", "No", "Yes"], key=f"diag_hd_{booking.id}")
                    smoking = st.selectbox("Smoking history (training categories)",
                        ["Not recorded", "former", "ever", "not current", "current", "never", "No Info"], key=f"diag_smoking_{booking.id}")
                    result_text = st.text_area("Optional technical note", key=f"diag_lab_note_{booking.id}")
                    blood_canonical = glucose * (18.0182 if glucose_unit == "mmol/L" else 1.0)
                    readings = {
                        "hba1c": {"value": hba1c, "unit": "%"},
                        "blood_glucose": {"value": glucose, "unit": glucose_unit,
                                          "canonical_value": blood_canonical, "canonical_unit": "mg/dL"},
                    }
                    readings["diabetes_features"] = {
                        "age": int(age), "gender": gender, "bmi": bmi,
                        "HbA1c_level": hba1c, "blood_glucose_level": blood_canonical,
                        "hypertension": {"No": 0, "Yes": 1}.get(htn),
                        "heart_disease": {"No": 0, "Yes": 1}.get(heart),
                        "smoking_history": smoking,
                    }
                else:
                    result_text = st.text_area("Laboratory result text", key=f"diag_text_{booking.id}")
                edit_note = st.text_input("Correction note (required when replacing an existing result)" if result else "Upload note",
                                          key=f"diag_edit_note_{booking.id}")
                submitted = st.form_submit_button("Save result" if not result else "Save corrected result")
            if submitted:
                try:
                    if result and not edit_note.strip():
                        raise HMSError("Enter a correction note to preserve why the result changed.")
                    if readings and "diabetes_features" in readings:
                        validate_diabetes_features(readings["diabetes_features"])
                    diagnostic_svc.save_result(
                        session, settings=settings,
                        admin=admin, booking_id=booking.id, test_date=test_date, result_text=result_text,
                        image_filename=image_file.name if image_file else None,
                        image_bytes=image_file.getvalue() if image_file else None,
                        readings=readings, edit_note=edit_note,
                    )
                    st.success("Result saved; previous versions are retained and doctor verification is pending.")
                    st.rerun()
                except HMSError as exc:
                    st.error(str(exc))

    st.subheader("AI model registry")
    st.caption("Only artifacts supplied separately and matched to verified class labels can be activated. Model predictions are not clinically validated.")
    for model in diagnostic_svc.list_model_registry(session):
        path = artifact_path(model)
        st.write(f"**{model.name}** · {model.architecture} · version {model.version} · {'active' if model.active else 'inactive'} · artifact {'present' if path.is_file() else 'missing'}")
        if model.availability_note:
            st.caption(model.availability_note)
        if model.active:
            if st.button("Deactivate model", key=f"ai_model_off_{model.id}"):
                try:
                    diagnostic_svc.set_model_active(session, admin, model.id, False)
                    st.rerun()
                except HMSError as exc:
                    st.error(str(exc))
        elif path.is_file() and model.class_labels:
            version = st.text_input("Verified artifact version", key=f"ai_version_{model.id}")
            if st.button("Validate and activate", key=f"ai_model_on_{model.id}"):
                try:
                    diagnostic_svc.set_model_active(session, admin, model.id, True, version)
                    st.success("Artifact output schema verified and model activated.")
                    st.rerun()
                except HMSError as exc:
                    st.error(str(exc))


def _privacy_requests(session, admin):
    st.subheader("Patient privacy request inbox")
    pending = list(session.scalars(select(PrivacyRequest).where(
        PrivacyRequest.status == "pending"
    ).order_by(PrivacyRequest.created_at)))
    if not pending:
        st.info("No pending patient privacy requests.")
    for row in pending:
        patient = session.get(Patient, row.patient_id)
        st.write(f"Request #{row.id} · {patient.patient_code if patient else 'Patient'} · {row.scope.replace('_', ' ').title()} · {row.created_at:%Y-%m-%d %H:%M}")
        st.write(row.message)
        if row.target_doctor_id:
            doctor = session.get(Doctor, row.target_doctor_id)
            st.caption(f"Doctor: {doctor.full_name if doctor else 'Unknown'}")
        note = st.text_input("Review note", key=f"privacy_note_{row.id}")
        a, b = st.columns(2)
        for column, approve, label in [(a, True, "Review and approve"), (b, False, "Reject request")]:
            if column.button(label, key=f"privacy_{row.id}_{approve}"):
                try:
                    ops_svc.review_privacy_request(session, admin, row.id, approve, note)
                    st.rerun()
                except HMSError as exc:
                    st.error(str(exc))
    st.subheader("Recently reviewed")
    reviewed = session.scalars(
        select(PrivacyRequest).where(PrivacyRequest.status != "pending")
        .order_by(PrivacyRequest.reviewed_at.desc()).limit(50)
    )
    for row in reviewed:
        st.caption(f"#{row.id} · {row.status} · {row.review_note or ''}")


def _audit(session):
    st.subheader("System Governance & Audit Logs")
    cat = st.radio("Audit Stream", ["System Events (AuditEvent)", "Access & Disclosure History (AccessHistory)"])
    filter_txt = st.text_input("Filter action keyword (e.g. login, emergency, grant, report)")
    if cat.startswith("System"):
        q = select(AuditEvent)
        if filter_txt.strip():
            q = q.where(AuditEvent.action.ilike(f"%{filter_txt.strip()}%"))
        rows = list(session.scalars(q.order_by(AuditEvent.id.desc()).limit(150)))
        for ev in rows:
            st.write(f"🕒 **{ev.created_at}** | Action: `{ev.action}` | Actor: User #{ev.actor_user_id} | Target: `{ev.entity_type}:{ev.entity_id}` | Details: {ev.details or ''}")
    else:
        q = select(AccessHistory)
        if filter_txt.strip():
            q = q.where(AccessHistory.action.ilike(f"%{filter_txt.strip()}%"))
        rows = list(session.scalars(q.order_by(AccessHistory.id.desc()).limit(150)))
        for ah in rows:
            st.write(f"🕒 **{ah.created_at}** | Action: `{ah.action}` | Actor: User #{ah.actor_user_id} | Patient: #{ah.patient_id or 'N/A'} | Doctor: #{ah.doctor_id or 'N/A'} | Report: #{ah.report_id or 'N/A'}")

