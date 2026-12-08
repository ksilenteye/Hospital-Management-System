from __future__ import annotations

import calendar
import html
import re
from datetime import date, datetime, time, timedelta

import streamlit as st
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from hms.config import Settings
from hms.errors import HMSError
from hms.models import (
    AccessDirection,
    AccessRequest,
    Appointment,
    ApprovalStatus,
    CorrectionRequest,
    CorrectionStatus,
    DoctorAttendance,
    DoctorLeave,
    WardRoundVisit,
    Department,
    DoctorPatientAccess,
    DoctorScheduleException,
    DoctorSchedule,
    DoctorWorkplace,
    EmergencyAccessRequest,
    EmergencyAccessGrant,
    FacilityRequest,
    FacilityType,
    HealthcareFacility,
    Patient,
    NurseAssignment,
    NursingTask,
    PatientObservation,
    PatientTransfer,
    PatientTransferItem,
    RequestStatus,
    ReviewStatus,
    Specialization,
    TransferStatus,
    Urgency,
    User,
    Admission, Bed, Ward, DiagnosticService, DiagnosticBooking, DiagnosticResult, FacilityRoom,
    ScribeConsent, ClinicalScribeSession, AIDoctorReview,
)
from hms.services import access as access_svc
from hms.services import directory as dir_svc
from hms.services import health as health_svc
from hms.services import reports as report_svc
from hms.services.auth import require_approved_doctor
from hms.services.health import current_version
from hms.models import Doctor, MedicalReport, ReportObservation
from hms.services.nursing import NURSING_TASK_CATEGORIES, create_task, list_task_types
from hms.services import appointments as appointment_svc
from hms.services import clinical as clinical_svc
from hms.services import operations as ops_svc
from hms.services import scribe as scribe_svc
from hms.services import diagnostics as diagnostic_svc
from hms.services import diagnostic_ai as diagnostic_ai_svc
from hms.ui.common import appointment_day_groups


def render_doctor(session: Session, user: User, settings: Settings) -> None:
    doctor = session.scalar(select(Doctor).where(Doctor.user_id == user.id))
    st.title("Doctor portal")
    if doctor is None or doctor.approval_status != ApprovalStatus.APPROVED:
        st.warning("Your registration is pending administrator approval. Clinical tools are disabled.")
        st.write(f"Status: {doctor.approval_status.value if doctor else 'missing'}")
        return

    # Critical alert banner
    crit_alerts = health_svc.list_pending_critical_alerts(session, user)
    if crit_alerts:
        st.error(f"🚨 **URGENT:** You have {len(crit_alerts)} Critical Observation Alert(s) requiring clinical acknowledgement!")
        with st.expander("Inspect & Acknowledge Critical Alerts", expanded=True):
            for alert in crit_alerts:
                pat = session.get(Patient, alert.patient_id)
                st.write(f"⚠️ **Alert #{alert.id}** for Patient code **{pat.patient_code if pat else 'unavailable'}** — {alert.notes}")
                col1, col2 = st.columns(2)
                with col1:
                    if st.button(f"Digital Sign-Off #{alert.id}", key=f"d_ack_{alert.id}"):
                        health_svc.record_digital_acknowledgement(
                            session, user, entity_type="observation", entity_id=alert.observation_id, notes="Signed off via portal"
                        )
                        st.success("Digital acknowledgement recorded.")
                        st.rerun()
                with col2:
                    with st.popover(f"Record Verbal Call #{alert.id}"):
                        cp_name = st.text_input("Spoke with (Name)", key=f"cp_{alert.id}")
                        call_notes = st.text_area("Call clinical notes", key=f"cn_{alert.id}")
                        if st.button("Submit Verbal Log", key=f"v_sub_{alert.id}"):
                            if cp_name:
                                health_svc.record_verbal_acknowledgement(
                                    session, user, entity_type="observation", entity_id=alert.observation_id,
                                    counterparty_name=cp_name, notes=call_notes, channel="phone",
                                )
                                st.success("Verbal telephonic acknowledgement recorded.")
                                st.rerun()
                            else:
                                st.error("Please enter the name of the person spoken with.")

    page = st.sidebar.radio(
        "Doctor menu",
        [
            "Overview",
            "Profile & assigned workplace",
            "Calendar & attendance",
            "Patients",
            "Observations & reports",
            "Appointments",
            "Calendar & diagnostics",
            "AI Diagnostic Assistant",
            "Inpatient care",
            "Clinical scribe (mock)",
            "Nursing tasks",
            "Emergency access",
            "Transfers",
        ],
    )
    if page == "Overview":
        _doctor_overview(session, user, doctor)
    elif page == "Profile & assigned workplace":
        _profile(session, user, doctor)
    elif page == "Calendar & attendance":
        _schedule(session, user, doctor)
    elif page == "Patients":
        _patients(session, user, doctor)
    elif page == "Observations & reports":
        _clinical(session, user, doctor, settings)
    elif page == "Appointments":
        _doctor_appointments(session, user)
    elif page == "Calendar & diagnostics":
        _doctor_calendar_diagnostics(session, user, doctor)
    elif page == "AI Diagnostic Assistant":
        _ai_diagnostic_assistant(session, user, doctor, settings)
    elif page == "Inpatient care":
        _doctor_inpatient_care(session, user, doctor)
    elif page == "Clinical scribe (mock)":
        _clinical_scribe_mock(session, user, doctor)
    elif page == "Nursing tasks":
        _nursing_tasks(session, user, doctor)
    elif page == "Emergency access":
        _emergency(session, user, doctor)
    else:
        _transfers(session, user, doctor)


def _doctor_overview(session, user, doctor):
    st.subheader("Today and upcoming work")
    today = date.today()
    tomorrow = today + timedelta(days=1)
    today_start = datetime.combine(today, time.min)
    tomorrow_start = datetime.combine(tomorrow, time.min)
    day_after = datetime.combine(tomorrow + timedelta(days=1), time.min)
    live_statuses = ("booked", "arrived", "ready", "in_progress")
    today_visits = list(session.scalars(select(Appointment).where(
        Appointment.doctor_id == doctor.id, Appointment.starts_at >= today_start,
        Appointment.starts_at < tomorrow_start, Appointment.status.in_(live_statuses)
    ).order_by(Appointment.starts_at)))
    tomorrow_visits = list(session.scalars(select(Appointment).where(
        Appointment.doctor_id == doctor.id, Appointment.starts_at >= tomorrow_start,
        Appointment.starts_at < day_after, Appointment.status.in_(live_statuses)
    ).order_by(Appointment.starts_at)))
    consulted_today = session.scalar(select(func.count(Appointment.id)).where(
        Appointment.doctor_id == doctor.id, Appointment.starts_at >= today_start,
        Appointment.starts_at < tomorrow_start, Appointment.status == "completed")) or 0
    consultations_total = session.scalar(select(func.count(Appointment.id)).where(
        Appointment.doctor_id == doctor.id, Appointment.status == "completed")) or 0
    outstanding_tasks = list(session.scalars(select(NursingTask).where(
        NursingTask.ordering_doctor_id == doctor.id,
        NursingTask.status.notin_(("completed", "cancelled"))
    ).order_by(NursingTask.due_at.asc()).limit(8)))
    cols = st.columns(5)
    cols[0].metric("Appointments today", len(today_visits))
    cols[1].metric("Appointments tomorrow", len(tomorrow_visits))
    cols[2].metric("Consulted today", consulted_today)
    cols[3].metric("Consulted total", consultations_total)
    cols[4].metric("Open tasks", len(outstanding_tasks))

    with st.expander("Today’s and tomorrow’s appointment list"):
        for label, visits in (("Today", today_visits), ("Tomorrow", tomorrow_visits)):
            st.markdown(f"**{label}**")
            if not visits:
                st.caption("No appointments")
            for visit in visits:
                patient = session.get(Patient, visit.patient_id)
                st.write(f"{visit.starts_at:%H:%M} · {patient.patient_code if patient else 'Patient'} · {visit.status.replace('_', ' ').title()}")

    st.markdown("#### Published working hours · next 7 days")
    workplaces = [row for row in session.scalars(select(DoctorWorkplace).where(
        DoctorWorkplace.doctor_id == doctor.id, DoctorWorkplace.active.is_(True)))
        if row.facility and row.facility.status.value == "active"]
    has_hours = False
    for workplace in workplaces:
        for offset in range(7):
            work_date = today + timedelta(days=offset)
            windows = dir_svc.schedule_windows_for_date(session, doctor.id, workplace.id, work_date)
            for window in windows:
                has_hours = True
                start = time(window.start_minute // 60, window.start_minute % 60)
                end = time(window.end_minute // 60, window.end_minute % 60)
                st.write(f"{work_date:%A, %d %b} · {start:%H:%M}–{end:%H:%M} · {workplace.facility.name}")
    if not has_hours:
        st.info("No working hours are published for the next 7 days. Contact administration if this is unexpected.")

    if outstanding_tasks:
        st.markdown("#### Tasks you assigned")
        for task in outstanding_tasks:
            patient = session.get(Patient, task.patient_id)
            due = task.due_at.strftime("%d %b %H:%M") if task.due_at else "no due time"
            st.write(f"{task.title} · {patient.patient_code if patient else 'Patient'} · {task.status.replace('_', ' ').title()} · due {due}")
    upcoming_leave = list(session.scalars(select(DoctorLeave).where(
        DoctorLeave.doctor_id == doctor.id, DoctorLeave.status.in_(("pending", "approved")),
        DoctorLeave.ends_at >= datetime.now()).order_by(DoctorLeave.starts_at).limit(5)))
    with st.expander("Leave requests and decisions"):
        if not upcoming_leave:
            st.caption("No pending or upcoming leave")
        for leave in upcoming_leave:
            st.write(f"{leave.starts_at:%d %b %Y %H:%M}–{leave.ends_at:%d %b %Y %H:%M} · {leave.status.title()} · {leave.reason or 'No reason provided'}")


def _nursing_tasks(session, user, doctor):
    st.subheader("Nursing tasks")
    st.caption("A task type classifies the request. The task title, patient, nurse, instructions, priority, and due time describe the specific work to complete.")
    relationships = list(session.scalars(select(DoctorPatientAccess).where(
        DoctorPatientAccess.doctor_id == doctor.id, DoctorPatientAccess.active.is_(True)
    )))
    patients = {p.id: p for p in (session.get(Patient, row.patient_id) for row in relationships) if p}
    if patients:
        assignments = list(session.scalars(select(NurseAssignment).where(
            NurseAssignment.active.is_(True), NurseAssignment.patient_id.in_(patients)
        )))
        choices = {}
        for row in assignments:
            nurse = session.get(User, row.nurse_user_id)
            patient = patients.get(row.patient_id)
            if nurse and patient:
                choices[f"{nurse.email} → {patient.full_name} ({patient.patient_code})"] = (nurse.id, patient.id)
        if choices:
            task_types = list_task_types(session)
            if not task_types:
                st.info("An administrator must configure a nursing task type before you can assign tasks.")
            else:
              with st.form("doctor_nursing_task"):
                selected = st.selectbox("Assigned nurse and patient", list(choices))
                task_type = st.selectbox("Task type", task_types,
                                         format_func=lambda row: f"{row.category} · {row.name}")
                category = task_type.category
                st.caption(f"Category: {category.replace('_', ' ').title()}")
                title = st.text_input("Task")
                instructions = st.text_area("Instructions")
                priority = st.selectbox("Priority", ["low", "normal", "high", "critical"])
                has_due = st.checkbox("Set due date and time", value=True)
                due_date = st.date_input("Due date", value=date.today() + timedelta(days=1))
                due_time = st.time_input("Due time", value=time(9, 0))
                submitted = st.form_submit_button("Assign task")
              if submitted:
                try:
                    nurse_id, patient_id = choices[selected]
                    due_at = datetime.combine(due_date, due_time) if has_due else None
                    create_task(session, user, nurse_id, patient_id, title, instructions, priority,
                                due_at, category=category, task_type_id=task_type.id)
                    st.success("Nursing task assigned.")
                    st.rerun()
                except HMSError as exc:
                    st.error(str(exc))
        else:
            st.info("An administrator must assign a nurse to one of your patients first.")
    else:
        st.info("You do not have an active patient relationship yet.")
    st.subheader("Task progress")
    tasks = list(session.scalars(select(NursingTask).where(
        NursingTask.patient_id.in_(patients or {-1})
    ).order_by(NursingTask.updated_at.desc()).limit(100)))
    for task in tasks:
        patient = patients.get(task.patient_id)
        nurse = session.get(User, task.nurse_user_id)
        st.write(f"{patient.full_name if patient else 'Patient'} · {task.title} · {task.status.replace('_', ' ').title()} · {nurse.email if nurse else 'Nurse'}")
        if task.outcome:
            st.caption(task.outcome)


def _doctor_appointments(session, user):
    st.subheader("My appointments")
    rows = appointment_svc.list_appointments(session, user)
    for visit_day, day_rows in appointment_day_groups(rows):
      st.subheader(visit_day.strftime("%A, %d %B %Y"))
      for appointment in day_rows:
        patient = session.get(Patient, appointment.patient_id)
        with st.container(border=True):
            st.write(f"**{appointment.starts_at:%Y-%m-%d %H:%M}** · {patient.full_name if patient else 'Patient'} · {patient.patient_code if patient else ''}")
            st.caption(f"{appointment.appointment_type.replace('_', ' ').title()} · {appointment.status.replace('_', ' ').title()}")
            if appointment.reason:
                st.write(appointment.reason)
            if appointment.status == "ready":
                if st.button("Start consultation", key=f"start_appt_{appointment.id}"):
                    appointment_svc.update_appointment(session, user, appointment.id, "in_progress")
                    st.session_state["active_consultation_dialog_id"] = appointment.id
                    st.rerun()
            elif appointment.status == "in_progress":
                if st.button("Open consultation", key=f"open_appt_{appointment.id}"):
                    st.session_state["active_consultation_dialog_id"] = appointment.id
                    st.rerun()
            elif appointment.status == "completed":
                if st.button("Review clinical documents", key=f"review_appt_{appointment.id}"):
                    st.session_state["active_consultation_dialog_id"] = appointment.id
                    st.rerun()
    active_id = st.session_state.get("active_consultation_dialog_id")
    if active_id:
        appointment = session.get(Appointment, active_id)
        doctor = session.scalar(select(Doctor).where(Doctor.user_id == user.id))
        if appointment and doctor and appointment.doctor_id == doctor.id and appointment.status in {"in_progress", "completed"}:
            _consultation_workspace(session, user, appointment)
        else:
            st.session_state.pop("active_consultation_dialog_id", None)


@st.dialog("Consultation workspace", width="large")
def _consultation_workspace(session, user, appointment):
    patient = session.get(Patient, appointment.patient_id)
    st.caption(f"{patient.full_name if patient else 'Patient'} · {appointment.starts_at:%d %b %Y, %H:%M}")
    if appointment.status == "in_progress":
        _encounter_scribe_mock(session, user, appointment)
    _encounter_documents(session, user, appointment)
    if appointment.status == "in_progress" and st.button("Complete consultation", key=f"dialog_complete_{appointment.id}"):
        appointment_svc.update_appointment(session, user, appointment.id, "completed")
        st.session_state.pop("active_consultation_dialog_id", None)
        st.rerun()
    if st.button("Close workspace", key=f"dialog_close_{appointment.id}"):
        st.session_state.pop("active_consultation_dialog_id", None)
        st.rerun()


def _encounter_scribe_mock(session, user, appointment):
    st.markdown("#### Clinical Scribe (mock)")
    st.caption("Text-only mock: no microphone, audio capture, or speech recognition. Enter/paste text with labels; review and approve extracted fields before applying them. Highlights are review cues, not diagnoses.")
    consent = session.scalar(select(ScribeConsent).where(
        ScribeConsent.appointment_id == appointment.id).order_by(
            ScribeConsent.consented_at.desc(), ScribeConsent.id.desc()))
    allowed = bool(consent and consent.consented and not consent.revoked_at)
    if not allowed:
        st.info("Obtain the patient's explicit consent before using the mock scribe.")
        if st.button("Record patient consent", key=f"dialog_consent_{appointment.id}"):
            scribe_svc.record_consent(session, user, appointment.id, True)
            st.rerun()
        return
    st.success(f"Patient consent recorded at {consent.consented_at:%Y-%m-%d %H:%M}.")
    active = session.scalar(select(ClinicalScribeSession).where(
        ClinicalScribeSession.appointment_id == appointment.id,
        ClinicalScribeSession.state == "recording"))
    if not active:
        if st.button("Start mock scribe", key=f"dialog_scribe_start_{appointment.id}"):
            scribe_svc.start_mock_session(session, user, appointment.id)
            st.rerun()
    else:
        transcript = st.text_area("Manual transcript text", key=f"dialog_scribe_text_{active.id}",
                                  placeholder="Presenting complaint: ...\nSymptoms: ...\nHistory: ...\nExam: ...\nAssessment: ...\nPlan: ...")
        if st.button("Stop and extract labeled fields", key=f"dialog_scribe_stop_{active.id}"):
            scribe_svc.stop_mock_session(session, user, active.id, transcript)
            st.rerun()
    latest = session.scalar(select(ClinicalScribeSession).where(
        ClinicalScribeSession.appointment_id == appointment.id).order_by(ClinicalScribeSession.started_at.desc()))
    if latest and latest.transcript:
        keywords = re.compile(r"(?i)\b(pain|fever|shortness of breath|chest pain|allergy|allergies|bleeding|dizziness|urgent)\b")
        safe = html.escape(latest.transcript)
        safe = keywords.sub(lambda m: f'<mark>{m.group(0)}</mark>', safe)
        st.markdown(f"<div style='white-space:pre-wrap'>{safe}</div>", unsafe_allow_html=True)
        st.write("Extracted fields for review")
        st.json(latest.extracted_items or {})
        if latest.state == "review_pending" and latest.extracted_items:
            selected = st.multiselect("Approve fields for use in this report", list(latest.extracted_items),
                                      key=f"dialog_scribe_approve_fields_{latest.id}")
            if st.button("Approve selected fields", key=f"dialog_scribe_approve_{latest.id}"):
                scribe_svc.approve_mock_items(session, user, latest.id, selected)
                st.rerun()
        if latest.approved_items:
            st.success("Doctor-reviewed fields. Applying them places editable text in the report draft.")
            st.json(latest.approved_items)
            if st.button("Apply reviewed fields to report", key=f"dialog_scribe_apply_{latest.id}"):
                mapping = {"presenting_complaints": "presenting_complaints", "symptoms": "symptoms_duration",
                           "duration": "symptoms_duration", "medical_history": "relevant_history",
                           "medication_mentions": "relevant_history", "allergy_mentions": "relevant_history",
                           "examination_findings": "examination_findings", "assessment": "assessment",
                           "follow_up_actions": "treatment_follow_up_plan"}
                combined = {}
                for field, value in latest.approved_items.items():
                    target = mapping.get(field)
                    if target:
                        combined[target] = (combined.get(target, "") + ("\n" if combined.get(target) else "") + value)
                for target, value in combined.items():
                    st.session_state[f"consult_report_{appointment.id}_{target}"] = value
                st.rerun()


def _doctor_calendar_diagnostics(session, user, doctor):
    st.subheader("My appointment calendar")
    mode = st.selectbox("View", ["Daily", "Weekly", "Monthly"], key="doctor_cal_mode")
    day = st.date_input("Date", value=date.today(), key="doctor_cal_date")
    if mode == "Daily": start = day; end = day + timedelta(days=1)
    elif mode == "Weekly": start = day - timedelta(days=day.weekday()); end = start + timedelta(days=7)
    else:
        start = day.replace(day=1); end = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    for appointment in appointment_svc.list_appointments(session, user):
        if start <= appointment.starts_at.date() < end:
            patient = session.get(Patient, appointment.patient_id)
            room = session.get(FacilityRoom, appointment.room_id) if appointment.room_id else None
            st.write(f"{appointment.starts_at:%a %Y-%m-%d %H:%M} · {patient.patient_code if patient else 'Patient'} · {appointment.status.title()} · {room.name if room else 'Room unassigned'}")
    st.subheader("Refer a patient for a diagnostic service")
    relationships = list(session.scalars(select(DoctorPatientAccess).where(
        DoctorPatientAccess.doctor_id == doctor.id, DoctorPatientAccess.active.is_(True))))
    patients = {f"{p.full_name} · {p.patient_code}": p.id for rel in relationships if (p := session.get(Patient, rel.patient_id))}
    services = list(session.scalars(select(DiagnosticService).where(DiagnosticService.active.is_(True))))
    if patients and services:
        with st.form("doctor_diagnostic_referral"):
            patient_label = st.selectbox("Patient", list(patients))
            service = st.selectbox("Service", services, format_func=lambda row: f"{row.name} · {row.service_type}")
            reason = st.text_area("Referral reason")
            submitted = st.form_submit_button("Create referral")
        if submitted:
            try:
                ops_svc.issue_diagnostic_referral(session, user, patients[patient_label], service.id, reason)
                st.success("Diagnostic referral created for patient booking.")
                st.rerun()
            except HMSError as exc:
                st.error(str(exc))
    st.subheader("Verify diagnostic results")
    accessible = diagnostic_svc.doctor_accessible_results(session, user)
    pending = [(booking, service, result) for booking, service, result in accessible
               if result.status == "pending_verification"]
    if not pending:
        st.info("No patient-authorized diagnostic results are awaiting verification.")
    for booking, service, result in pending:
        patient = session.get(Patient, booking.patient_id)
        with st.expander(f"Result #{result.id} · {patient.patient_code if patient else 'Patient'} · booking #{booking.id}"):
            st.caption(f"{service.name} · {result.result_type} · test date {result.test_date or 'not recorded'}")
            if result.result_text:
                st.write(result.result_text)
            if result.readings:
                st.json(result.readings)
            if st.button("Verify result", key=f"verify_diag_{result.id}"):
                try:
                    ops_svc.verify_diagnostic_result(session, user, result.id)
                    st.success("Result verified.")
                    st.rerun()
                except HMSError as exc:
                    st.error(str(exc))
    for _, _, result in accessible:
        if result.status == "verified" and result.verified_by_user_id == user.id:
            if st.button(f"Release result #{result.id} to patient", key=f"release_diag_{result.id}"):
                try:
                    ops_svc.release_diagnostic_result(session, user, result.id)
                    st.success("Verified result released to the patient portal.")
                    st.rerun()
                except HMSError as exc:
                    st.error(str(exc))


def _ai_diagnostic_assistant(session, user, doctor, settings):
    st.subheader("AI Diagnostic Assistant")
    st.warning(
        "Academic decision-support prototype only. Outputs are not clinically validated, "
        "are not diagnoses, and must not independently determine treatment."
    )
    st.caption("AI analysis runs only after you select a patient-authorized diagnostic result and explicitly confirm the request. Uploading a result never starts analysis.")
    rows = diagnostic_svc.doctor_accessible_results(session, user)
    if not rows:
        st.info("No diagnostic results are currently shared with you. Patients manage result-specific permissions in Sharing & transfers.")
        return
    labels = {}
    for booking, service, result in rows:
        patient = session.get(Patient, booking.patient_id)
        labels[f"{patient.patient_code if patient else 'Patient'} · booking #{booking.id} · {service.name} · result #{result.id} · {result.status}"] = result.id
    selected = st.selectbox("Authorized diagnostic history", list(labels))
    result_id = labels[selected]
    booking, service, result = next(row for row in rows if row[2].id == result_id)
    st.write(f"Test: **{service.name}** · type: {service.service_type} · booking #{booking.id}")
    st.write(f"Test date: {result.test_date or 'not recorded'} · status: {result.status.replace('_', ' ').title()} · result version is preserved for each analysis.")
    if result.result_text:
        st.write(result.result_text)
    if result.readings:
        st.json(result.readings)
    if result.image_path:
        try:
            image_bytes = diagnostic_svc.read_result_image(session, settings, user, result.id)
            st.image(image_bytes, caption=f"Authorized diagnostic image · result #{result.id}")
        except HMSError as exc:
            st.error(str(exc))
            return
    candidates = diagnostic_ai_svc.candidate_models(session, service)
    ready = diagnostic_ai_svc.compatible_models(session, service, result)
    if candidates:
        st.subheader("Compatible model artifacts")
        from hms.ml.inference import artifact_path
        for model in candidates:
            path = artifact_path(model)
            label_status = "class labels registered" if model.class_labels else "class labels not verified"
            state = "available" if model in ready else ("artifact missing" if not path.is_file() else "inactive or schema not verified")
            st.write(f"{model.name} · {model.architecture} · version {model.version} · {state} · {label_status}")
            if model.availability_note:
                st.caption(model.availability_note)
    if not ready:
        st.info("No compatible, activated trained artifact is available for this result. No prediction has been generated.")
    elif booking.status not in {"result_uploaded", "completed"}:
        st.info("The diagnostic booking must be completed before AI analysis.")
    else:
        chosen_model = st.selectbox("Model", ready, format_func=lambda model: f"{model.name} · {model.version}")
        if chosen_model.model_key == "diabetes_hist_gradient_boosting_default":
            st.caption("Decision threshold: 0.50 (default operating point). The stored score is the model probability for class 1.")
        elif chosen_model.model_key == "diabetes_f2_optimized":
            st.caption("Decision threshold: 0.157136 (F₂-selected operating point). This favors recall and may flag more cases for follow-up.")
        if chosen_model.model_key == "brain_tumor_effnetb0":
            st.warning("Experimental MRI model: its notebook mixed original training and testing images before splitting. Its evaluation is not an independent test.")
            from hms.ml.inference import assess_brain_mri_image
            try:
                brain_image = diagnostic_svc.read_result_image(session, settings, user, result.id)
                brain_image_ok, brain_image_message = assess_brain_mri_image(brain_image)
            except HMSError as exc:
                brain_image_ok, brain_image_message = False, str(exc)
            if brain_image_ok:
                st.info(brain_image_message)
            else:
                st.error(brain_image_message)
        elif chosen_model.model_key in {"lung_resnet50", "lung_efficientnetv2_l"}:
            from hms.ml.inference import assess_lung_xray_image
            try:
                xray_image = diagnostic_svc.read_result_image(session, settings, user, result.id)
                brain_image_ok, xray_image_message = assess_lung_xray_image(xray_image)
            except HMSError as exc:
                brain_image_ok, xray_image_message = False, str(exc)
            if brain_image_ok:
                st.info(xray_image_message)
            else:
                st.error(xray_image_message)
        else:
            brain_image_ok = True
        confirmed = st.checkbox("I confirm this is the intended patient result and I am requesting a non-diagnostic model analysis.")
        if st.button("Run AI Analysis", disabled=(not confirmed or not brain_image_ok), key=f"run_ai_{result.id}_{chosen_model.id}"):
            try:
                with st.spinner("Running the selected model and preparing its bounded explanation..."):
                    analysis, prediction = diagnostic_ai_svc.run_analysis(
                        session, settings, user, result.id, chosen_model.model_key)
                st.success(f"Analysis #{analysis.id} completed.")
                st.rerun()
            except HMSError as exc:
                st.error(str(exc))

    st.subheader("Analysis history and doctor review")
    history = [row for row in diagnostic_ai_svc.doctor_analysis_history(session, user)
               if row[0].diagnostic_result_id == result.id]
    if not history:
        st.caption("No completed analysis history exists for this result.")
    for analysis, prediction, model, _result in history:
        saved_version = (analysis.input_metadata or {}).get("model_version", model.version)
        saved_key = (analysis.input_metadata or {}).get("model_key", model.model_key)
        st.markdown(f"**Analysis #{analysis.id} · {saved_key} {saved_version} · {analysis.completed_at}**")
        st.write(f"Predicted class: **{prediction.predicted_class}**")
        if prediction.score is not None:
            st.write(f"Model score: {prediction.score:.4f}")
        if prediction.class_scores:
            st.json(prediction.class_scores)
        if prediction.feature_contributions:
            st.write("Feature contribution metadata:")
            st.json(prediction.feature_contributions)
        if prediction.heatmap_path:
            try:
                st.image(diagnostic_ai_svc.read_prediction_heatmap(
                    session, settings, user, analysis.id,
                ), caption="Optional Grad-CAM overlay · highlights are not a diagnosis")
            except HMSError as exc:
                st.caption(str(exc))
        st.info((prediction.explanation_metadata or {}).get("text", "No explanation metadata was returned."))
        st.caption((prediction.explanation_metadata or {}).get("limitations", diagnostic_ai_svc.LIMITATION))
        existing = session.scalar(select(AIDoctorReview).where(
            AIDoctorReview.analysis_id == analysis.id, AIDoctorReview.doctor_id == doctor.id))
        with st.form(f"ai_review_{analysis.id}"):
            status_options = list(diagnostic_ai_svc.REVIEW_STATUSES)
            status_index = status_options.index(existing.review_status) if existing and existing.review_status in status_options else 0
            review_status = st.selectbox("Review status", status_options, index=status_index,
                                         key=f"ai_rs_{analysis.id}")
            agreement_options = ["uncertain", "agrees", "disagrees"]
            agreement_index = agreement_options.index(existing.agreement) if existing and existing.agreement in agreement_options else 0
            agreement = st.selectbox("Agreement with model output", agreement_options, index=agreement_index,
                                     key=f"ai_ag_{analysis.id}")
            interpretation = st.text_area("Doctor interpretation", existing.interpretation if existing else "",
                                          key=f"ai_interp_{analysis.id}")
            observations = st.text_area("Additional observations", existing.additional_observations or "" if existing else "",
                                        key=f"ai_obs_{analysis.id}")
            assessment = st.text_area("Clinical assessment", existing.clinical_assessment if existing else "",
                                      key=f"ai_assess_{analysis.id}")
            save_review = st.form_submit_button("Save doctor review")
        if save_review:
            try:
                diagnostic_ai_svc.save_doctor_review(
                    session, user, analysis.id, review_status=review_status, agreement=agreement,
                    interpretation=interpretation, additional_observations=observations,
                    clinical_assessment=assessment,
                )
                st.success("Doctor review saved separately from the model prediction.")
                st.rerun()
            except HMSError as exc:
                st.error(str(exc))


def _doctor_inpatient_care(session, user, doctor):
    st.subheader("My admitted patients")
    rows = list(session.scalars(select(Admission).where(
        Admission.treating_doctor_id == doctor.id, Admission.status == "admitted")))
    if not rows:
        st.info("No admitted patients are assigned to you.")
    for row in rows:
        patient = session.get(Patient, row.patient_id)
        bed = session.get(Bed, row.bed_id)
        ward = session.get(Ward, bed.ward_id) if bed else None
        st.write(f"{patient.patient_code if patient else 'Patient'} · {patient.full_name if patient else ''} · {ward.name if ward else 'Ward'} / {bed.name if bed else 'Bed'} · {row.admission_reason}")


def _clinical_scribe_mock(session, user, doctor):
    st.subheader("Clinical scribe · text-only mock integration")
    st.warning("This build does not access a microphone, store audio, or run speech recognition. It records explicit consent and a visible mock session, then extracts only clinician-labeled text for doctor review. Nothing is added to the clinical report automatically.")
    appointments = [a for a in appointment_svc.list_appointments(session, user) if a.status == "in_progress"]
    if not appointments:
        st.info("Start a consultation before opening the scribe.")
        return
    amap = {f"Encounter #{a.id} · {a.starts_at:%Y-%m-%d %H:%M} · patient #{a.patient_id}": a for a in appointments}
    label = st.selectbox("Active encounter", list(amap))
    appointment = amap[label]
    st.subheader("Patient consent")
    consent = session.scalar(select(ScribeConsent).where(
        ScribeConsent.appointment_id == appointment.id).order_by(ScribeConsent.consented_at.desc()))
    if consent and consent.consented and not consent.revoked_at:
        st.success(f"Consent recorded at {consent.consented_at:%Y-%m-%d %H:%M}.")
        if st.button("Revoke scribe consent", key=f"revoke_scribe_{consent.id}"):
            scribe_svc.revoke_consent(session, user, consent.id)
            st.rerun()
    else:
        st.caption("Record the patient's explicit consent before starting.")
        if st.button("Record that patient consented", key=f"consent_scribe_{appointment.id}"):
            scribe_svc.record_consent(session, user, appointment.id, True)
            st.rerun()
    if consent and consent.consented and not consent.revoked_at:
        active = session.scalar(select(ClinicalScribeSession).where(
            ClinicalScribeSession.appointment_id == appointment.id,
            ClinicalScribeSession.state == "recording"))
        if not active and st.button("Start mock session", key=f"start_scribe_{appointment.id}"):
            try:
                scribe_svc.start_mock_session(session, user, appointment.id)
                st.rerun()
            except HMSError as exc:
                st.error(str(exc))
        if active:
            st.error("● MOCK SESSION ACTIVE — microphone recording is not connected.")
            transcript = st.text_area("Paste or enter transcript text for mock extraction", key=f"scribe_transcript_{active.id}")
            if st.button("Stop mock session and extract labeled fields", key=f"stop_scribe_{active.id}"):
                try:
                    scribe_svc.stop_mock_session(session, user, active.id, transcript)
                    st.rerun()
                except HMSError as exc:
                    st.error(str(exc))
    sessions = list(session.scalars(select(ClinicalScribeSession).where(
        ClinicalScribeSession.appointment_id == appointment.id).order_by(ClinicalScribeSession.started_at.desc())))
    for row in sessions:
        with st.expander(f"Mock session #{row.id} · {row.state}"):
            st.caption(f"Started {row.started_at:%Y-%m-%d %H:%M} · stopped {row.stopped_at or 'active'}")
            if row.transcript:
                st.text_area("Preserved text transcript", value=row.transcript, disabled=True, key=f"scribe_view_{row.id}")
                st.write("Extracted fields (unverified):")
                st.json(row.extracted_items or {})
            if row.state == "review_pending" and row.extracted_items:
                fields = st.multiselect("Doctor review: choose fields approved for possible manual inclusion", list(row.extracted_items), key=f"scribe_fields_{row.id}")
                if st.button("Approve selected fields", key=f"approve_scribe_{row.id}"):
                    try:
                        scribe_svc.approve_mock_items(session, user, row.id, fields)
                        st.success("Doctor review recorded. Copy only the reviewed fields into the encounter report if appropriate.")
                        st.rerun()
                    except HMSError as exc:
                        st.error(str(exc))
            if row.approved_items:
                st.success("Doctor-approved items")
                st.json(row.approved_items)


def _encounter_documents(session, user, appointment):
    reports = clinical_svc.reports_for_appointment(session, user, appointment.id)
    drafts = [row for row in reports if row.status == "draft"]
    finalized = [row for row in reports if row.status == "finalized"]
    draft = drafts[0] if drafts else None
    draft_version = clinical_svc.report_latest_version(session, draft) if draft else None
    initial = draft_version.content if draft_version else {}
    history_rows = health_svc.list_history_entries(session, user, appointment.patient_id)
    if not initial and history_rows:
        history = []
        for entry in history_rows:
            details = "; ".join(f"{key}: {value}" for key, value in (entry.payload or {}).items())
            history.append(f"{entry.category}: {details}" if details else entry.category)
        initial = {**initial, "relevant_history": "\n".join(history)}
    elif not history_rows:
        st.caption("No shared medical history is available to prefill. Ask the patient about relevant history and document their report.")
    st.markdown("#### Clinical report")
    if finalized:
        for report in finalized:
            latest = clinical_svc.report_latest_version(session, report)
            with st.expander(f"Finalized report #{report.id} · version {report.latest_version}" + (f" · amendment of #{report.amendment_of_id}" if report.amendment_of_id else "")):
                if latest:
                    for label, key in (("Presenting complaints", "presenting_complaints"), ("Symptoms and duration", "symptoms_duration"), ("Relevant medical history", "relevant_history"), ("Examination findings", "examination_findings"), ("Assessment / provisional impression", "assessment"), ("Treatment / follow-up plan", "treatment_follow_up_plan")):
                        st.write(f"**{label}:** {latest.content.get(key) or '—'}")
                st.caption(f"Finalized {report.finalized_at} UTC. Finalized versions are retained and cannot be edited.")
        if draft is None and st.button("Create report amendment", key=f"new_report_amendment_{appointment.id}"):
            source = clinical_svc.report_latest_version(session, finalized[-1])
            clinical_svc.save_report_draft(
                session, user, appointment.id, source.content if source else {}, amendment_of_id=finalized[-1].id
            )
            st.rerun()
    st.caption("Complaints = the main reason for visit. Symptoms and duration = details and timeline. History = known prior conditions, medicines, and allergies. Examination = objective findings you observe or measure. Assessment = your interpretation or provisional impression; it is distinct from the findings. Plan = treatment and follow-up. Drafts are private to the encounter team; finalized reports become visible to the patient.")
    with st.form(f"clinical_report_form_{appointment.id}_{draft.id if draft else 'new'}"):
        def report_value(field):
            return st.session_state.get(f"consult_report_{appointment.id}_{field}", initial.get(field, ""))
        complaint = st.text_area("Presenting complaints", value=report_value("presenting_complaints"), key=f"consult_report_{appointment.id}_presenting_complaints")
        symptoms = st.text_area("Symptoms and duration", value=report_value("symptoms_duration"), key=f"consult_report_{appointment.id}_symptoms_duration")
        history = st.text_area("Relevant medical history", value=report_value("relevant_history"), key=f"consult_report_{appointment.id}_relevant_history")
        examination = st.text_area("Examination findings · objective observations", value=report_value("examination_findings"), key=f"consult_report_{appointment.id}_examination_findings")
        assessment = st.text_area("Assessment / provisional clinical impression · interpretation", value=report_value("assessment"), key=f"consult_report_{appointment.id}_assessment")
        plan = st.text_area("Treatment / follow-up plan", value=report_value("treatment_follow_up_plan"), key=f"consult_report_{appointment.id}_treatment_follow_up_plan")
        save = st.form_submit_button("Save clinical report draft")
        finalize = st.form_submit_button("Finalize clinical report")
    values = {
        "presenting_complaints": complaint, "symptoms_duration": symptoms,
        "relevant_history": history, "examination_findings": examination,
        "assessment": assessment, "treatment_follow_up_plan": plan,
    }
    if save or finalize:
        try:
            saved = clinical_svc.save_report_draft(
                session, user, appointment.id, values, report_id=draft.id if draft else None
            )
            if finalize:
                clinical_svc.finalize_clinical_report(session, user, saved.id, values)
                st.success("Clinical report finalized and released to the patient portal.")
            else:
                st.success("Clinical report draft saved as a new version.")
            st.rerun()
        except HMSError as exc:
            st.error(str(exc))
    if draft:
        with st.expander(f"Draft version history · report #{draft.id}"):
            for version in session.scalars(select(clinical_svc.ClinicalReportVersion).where(
                clinical_svc.ClinicalReportVersion.report_id == draft.id
            ).order_by(clinical_svc.ClinicalReportVersion.version_number)):
                st.caption(f"Version {version.version_number} · {version.created_at} UTC · {version.state}")

    st.markdown("#### Prescription")
    prescriptions = clinical_svc.prescriptions_for_appointment(session, user, appointment.id)
    rx_drafts = [row for row in prescriptions if row.status == "draft"]
    rx_final = [row for row in prescriptions if row.status == "finalized"]
    rx_draft = rx_drafts[0] if rx_drafts else None
    rx_version = clinical_svc.prescription_latest_version(session, rx_draft) if rx_draft else None
    rx_initial = rx_version.items if rx_version else []
    for rx in rx_final:
        version = clinical_svc.prescription_latest_version(session, rx)
        with st.expander(f"Finalized prescription #{rx.id} · version {rx.latest_version}" + (f" · amendment of #{rx.amendment_of_id}" if rx.amendment_of_id else "")):
            st.caption(f"Finalized {rx.finalized_at} UTC")
            if version:
                for item in version.items:
                    st.write(f"{item['name']} {item['strength']} ({item['dosage_form']}) · dose {item['dose']} · {item['route']} · {item['frequency']} · {item['duration']}")
                    if item.get("instructions"):
                        st.caption(item["instructions"])
    if rx_final and rx_draft is None and st.button("Create prescription amendment", key=f"new_rx_amend_{appointment.id}"):
        clinical_svc.save_prescription_draft(
            session, user, appointment.id, rx_initial if rx_initial else clinical_svc.prescription_latest_version(session, rx_final[-1]).items,
            amendment_of_id=rx_final[-1].id,
        )
        st.rerun()
    medications = clinical_svc.active_medications(session)
    if not medications:
        st.info("The administrator must populate the Medicine catalogue before a prescription can be drafted.")
    else:
        count = st.number_input(
            "Number of medicines", min_value=1, max_value=5,
            value=max(1, min(5, len(rx_initial) or 1)), step=1,
            key=f"rx_count_{appointment.id}_{rx_draft.id if rx_draft else 'new'}",
        )
        with st.form(f"prescription_form_{appointment.id}_{rx_draft.id if rx_draft else 'new'}"):
            items = []
            for index in range(int(count)):
                prior = rx_initial[index] if index < len(rx_initial) else {}
                med_ids = [m.id for m in medications]
                previous_id = prior.get("medication_id")
                default_idx = med_ids.index(previous_id) if previous_id in med_ids else 0
                medication = st.selectbox(
                    f"Medicine {index + 1}", medications, index=default_idx,
                    format_func=lambda m: f"{m.name} · {m.strength} · {m.dosage_form}",
                    key=f"rx_med_{appointment.id}_{rx_draft.id if rx_draft else 'new'}_{index}",
                )
                st.caption(f"Composition: {medication.composition or 'not specified'}")
                dose = st.text_input("Dose", value=prior.get("dose", ""), key=f"rx_dose_{appointment.id}_{index}")
                routes = ["oral", "topical", "inhaled", "injection", "other"]
                prior_route = prior.get("route")
                route = st.selectbox("Route", routes, index=routes.index(prior_route) if prior_route in routes else 0,
                                     key=f"rx_route_{appointment.id}_{rx_draft.id if rx_draft else 'new'}_{index}")
                frequency = st.text_input("Frequency", value=prior.get("frequency", ""), key=f"rx_freq_{appointment.id}_{index}")
                duration = st.text_input("Duration", value=prior.get("duration", ""), key=f"rx_dur_{appointment.id}_{index}")
                instructions = st.text_input("Instructions", value=prior.get("instructions", ""), key=f"rx_inst_{appointment.id}_{index}")
                items.append({"medication_id": medication.id, "dose": dose, "route": route,
                              "frequency": frequency, "duration": duration, "instructions": instructions})
            save_rx = st.form_submit_button("Save prescription draft")
            finalize_rx = st.form_submit_button("Finalize prescription")
        if save_rx or finalize_rx:
            try:
                saved = clinical_svc.save_prescription_draft(
                    session, user, appointment.id, items,
                    prescription_id=rx_draft.id if rx_draft else None,
                )
                if finalize_rx:
                    clinical_svc.finalize_prescription(session, user, saved.id, items)
                    st.success("Prescription finalized and released to the patient portal.")
                else:
                    st.success("Prescription draft saved as a new version.")
                st.rerun()
            except HMSError as exc:
                st.error(str(exc))


def _profile(session, user, doctor):
    st.write(f"Doctor code: `{doctor.doctor_code}`")
    st.write(f"License: {doctor.license_number}")
    specs = list(session.scalars(select(Specialization)))
    current = {s.specialization_id for s in doctor.specializations}
    names = {s.name: s.id for s in specs}
    chosen = st.multiselect("Specializations", list(names), default=[s.name for s in specs if s.id in current])
    if st.button("Save specializations"):
        dir_svc.set_specializations(session, user, [names[n] for n in chosen])
        st.success("Saved.")
    st.subheader("Assigned workplace")
    st.caption("Hospital and department assignments are managed by hospital administration.")
    active_rows=0
    for wp in doctor.workplaces:
        fac=wp.facility
        dept=session.get(Department,wp.department_id) if wp.department_id else None
        effective=bool(wp.active and fac and fac.status.value=="active")
        active_rows += int(effective)
        st.write(f"{fac.name if fac else 'Unknown hospital'} · {dept.name if dept else 'Department pending'} · {'Active' if effective else 'Inactive'}")
    if not active_rows:
        st.info("You do not currently have an active hospital assignment. Contact administration.")


def _format_schedule_minute(value: int) -> str:
    return "24:00" if value == 24 * 60 else f"{value // 60:02d}:{value % 60:02d}"


def _schedule(session, user, doctor):
    wps=[w for w in session.scalars(select(DoctorWorkplace).where(DoctorWorkplace.doctor_id==doctor.id,DoctorWorkplace.active.is_(True)))
         if w.facility and w.facility.status.value=="active"]
    if not wps:
        st.info("No active hospital assignment is available. Contact administration.")
        return
    wp=st.selectbox("Assigned hospital",wps,format_func=lambda w:f"{w.facility.name} · {session.get(Department,w.department_id).name if w.department_id and session.get(Department,w.department_id) else 'Department pending'}")
    st.caption("Your working days and hours are published by hospital management. You can record attendance and request leave here.")
    attendance=session.scalar(select(DoctorAttendance).where(DoctorAttendance.doctor_id==doctor.id,DoctorAttendance.workplace_id==wp.id,DoctorAttendance.check_out_at.is_(None)))
    a,b=st.columns([2,1])
    with a:
        st.success(f"Checked in at {attendance.check_in_at:%Y-%m-%d %H:%M} UTC") if attendance else st.info("Not checked in")
    with b:
        if attendance:
            if st.button("Check out",key=f"att_out_{doctor.id}_{wp.id}"):
                dir_svc.check_out(session,user,wp.id); st.rerun()
        elif st.button("Check in",key=f"att_in_{doctor.id}_{wp.id}"):
            dir_svc.check_in(session,user,wp.id); st.rerun()
    st.subheader("Appointment capacity")
    st.caption(f"Management requires at least {doctor.minimum_appointments_per_hour} appointment(s) per hour. You may choose a higher capacity up to 6 per hour.")
    current_rows=list(session.scalars(select(DoctorSchedule).where(DoctorSchedule.doctor_id==doctor.id,DoctorSchedule.workplace_id==wp.id,DoctorSchedule.is_cancelled.is_(False))))
    cancelled_rows=list(session.scalars(select(DoctorSchedule).where(
        DoctorSchedule.doctor_id==doctor.id, DoctorSchedule.workplace_id==wp.id,
        DoctorSchedule.is_cancelled.is_(True)).order_by(DoctorSchedule.weekday, DoctorSchedule.start_minute)))
    current_rate=current_rows[0].appointments_per_hour if current_rows else max(doctor.minimum_appointments_per_hour,2)
    rates=list(range(doctor.minimum_appointments_per_hour,7))
    rate=st.selectbox("Appointments per hour",rates,index=(rates.index(current_rate) if current_rate in rates else 0),key=f"capacity_{doctor.id}_{wp.id}")
    if st.button("Save capacity",key=f"capacity_save_{doctor.id}_{wp.id}"):
        try: dir_svc.doctor_set_appointment_capacity(session,user,wp.id,rate); st.success("Capacity updated."); st.rerun()
        except HMSError as exc: st.error(str(exc))
    st.subheader("Published calendar")
    if cancelled_rows:
        with st.expander("Cancelled schedule history"):
            weekday_names=["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"]
            for row in cancelled_rows:
                st.caption(f"{weekday_names[row.weekday]} · {_format_schedule_minute(row.start_minute)}–{_format_schedule_minute(row.end_minute)} · cancelled")
    focus=st.date_input("Calendar date",value=date.today(),key=f"doctor_calendar_{doctor.id}_{wp.id}")
    windows=dir_svc.schedule_windows_for_date(session,doctor.id,wp.id,focus)
    if windows:
        st.write(" · ".join(f"{_format_schedule_minute(w.start_minute)}–{_format_schedule_minute(w.end_minute)} · {60//w.slot_duration_minutes} appointments/hour" for w in windows))
    else: st.info("No published working hours for this date.")
    begin=datetime.combine(focus,time.min); finish=begin+timedelta(days=1)
    for appt in session.scalars(select(Appointment).where(Appointment.doctor_id==doctor.id,Appointment.starts_at>=begin,Appointment.starts_at<finish).order_by(Appointment.starts_at)):
        patient=session.get(Patient,appt.patient_id); end_at=appt.ends_at or appt.starts_at+timedelta(minutes=30)
        tag=" · PATIENT ACTION NEEDED" if appt.needs_reschedule else ""
        st.write(f"{appt.starts_at:%H:%M}–{end_at:%H:%M} · {patient.patient_code if patient else 'Patient'} · {appt.status.title()}{tag}")
    rounds=list(session.scalars(select(WardRoundVisit).where(WardRoundVisit.doctor_id==doctor.id,WardRoundVisit.scheduled_at>=begin,WardRoundVisit.scheduled_at<finish).order_by(WardRoundVisit.scheduled_at)))
    for visit in rounds:
        admission=session.get(Admission,visit.admission_id); bed=session.get(Bed,admission.bed_id) if admission else None; ward=session.get(Ward,bed.ward_id) if bed else None; patient=session.get(Patient,admission.patient_id) if admission else None
        st.info(f"Ward round {visit.scheduled_at:%H:%M} · {patient.patient_code if patient else 'Patient'} · {ward.name if ward else 'Ward'} / Bed {bed.name if bed else '?'} · {visit.note or ''}")
    st.subheader("Request leave")
    with st.form(f"doctor_leave_request_{doctor.id}"):
        left,right=st.columns(2)
        with left: start_date=st.date_input("From date",value=date.today()+timedelta(days=1)); start_time=st.time_input("From time",value=time(9,0))
        with right: end_date=st.date_input("To date",value=date.today()+timedelta(days=1)); end_time=st.time_input("To time",value=time(17,0))
        reason=st.text_input("Reason (optional)")
        if st.form_submit_button("Submit leave request"):
            try:
                ops_svc.request_doctor_leave(session,user,datetime.combine(start_date,start_time),datetime.combine(end_date,end_time),reason)
                st.success("Request sent to management."); st.rerun()
            except HMSError as exc: st.error(str(exc))
    for leave in session.scalars(select(DoctorLeave).where(DoctorLeave.doctor_id==doctor.id).order_by(DoctorLeave.created_at.desc()).limit(20)):
        st.caption(f"{leave.starts_at:%Y-%m-%d %H:%M}–{leave.ends_at:%Y-%m-%d %H:%M} · {leave.status.title()} · {leave.decision_note or leave.reason or ''}")


def _patients(session, user, doctor):
    q = st.text_input("Search by patient code")
    if q and st.button("Search"):
        try:
            rows = access_svc.search_patients(session, user, q)
            for p in rows:
                st.write(f"Patient code: {p.patient_code}")
                if st.button("Request care relationship", key=f"pr{p.id}"):
                    access_svc.request_relationship(session, user, patient_id=p.id)
                    st.success("Care-relationship request sent. The patient must separately authorize each record type or item.")
        except HMSError as exc:
            st.error(str(exc))
    outgoing = list(session.scalars(select(AccessRequest).where(
        AccessRequest.doctor_id == doctor.id,
        AccessRequest.direction == AccessDirection.DOCTOR_TO_PATIENT,
        AccessRequest.status == RequestStatus.PENDING,
    ).order_by(AccessRequest.created_at.desc())))
    if outgoing:
        st.subheader("Your pending patient requests")
        for req in outgoing:
            patient = session.get(Patient, req.patient_id)
            st.info(f"Pending with {patient.patient_code if patient else 'patient'} · request #{req.id}")
    st.subheader("Incoming patient requests")
    for req in session.scalars(
        select(AccessRequest).where(
            AccessRequest.doctor_id == doctor.id,
            AccessRequest.direction == AccessDirection.PATIENT_TO_DOCTOR,
            AccessRequest.status == RequestStatus.PENDING,
        )
    ):
        st.write(f"#{req.id} patient {req.patient_id}")
        if st.button("Accept", key=f"pa{req.id}"):
            access_svc.resolve_relationship(session, user, req.id, True)
            st.rerun()
        if st.button("Reject", key=f"pj{req.id}"):
            access_svc.resolve_relationship(session, user, req.id, False)
            st.rerun()
    st.subheader("Care relationships")
    st.caption("Accepting a care relationship does not automatically grant medical-record access.")
    for identifier in access_svc.list_relationship_identifiers(session, user):
        st.write(f"Patient code: {identifier.patient_code}")


def _clinical(session, user, doctor, settings):
    identifiers = access_svc.list_relationship_identifiers(session, user)
    if not identifiers:
        st.info("No authorized patients.")
        return
    st.caption("Only records explicitly shared with you, approved transfers, or separately approved emergency scope are shown.")
    patient_codes = {identifier.patient_code: identifier.id for identifier in identifiers}
    patient_code = st.selectbox("Patient", list(patient_codes))
    patient_id = patient_codes[patient_code]
    st.subheader("Observations")
    authorized_observations = health_svc.list_observations(session, user, patient_id)
    if not authorized_observations:
        st.caption("No observations are currently authorized for display. This does not indicate whether restricted records exist.")
    for obs in authorized_observations:
        ver = current_version(session, user, obs.id)
        crit = "🚨 [CRITICAL] " if obs.is_critical else ""
        ref = f" [Ref: {ver.reference_range}]" if ver and ver.reference_range else ""
        unit_str = f" {ver.unit}" if ver and ver.unit else ""
        st.write(f"#{obs.id} {crit}{obs.type.name}: {ver.value_numeric or ver.payload}{unit_str}{ref} [{obs.review_status.value}] source={obs.source.value}")
        if obs.review_status != ReviewStatus.CLINICALLY_REVIEWED and st.button("Mark reviewed", key=f"rvw{obs.id}"):
            health_svc.review_observation(session, user, obs.id, ReviewStatus.CLINICALLY_REVIEWED)
            st.rerun()
    st.subheader("Authorized medical history")
    for entry in health_svc.list_history_entries(session, user, patient_id):
        st.write(f"{entry.category}: {entry.payload}")
    st.subheader("Correction requests")
    for req in session.scalars(select(CorrectionRequest).where(CorrectionRequest.status == CorrectionStatus.PENDING)):
        obs = session.get(PatientObservation, req.observation_id)
        if obs and obs.patient_id == patient_id and access_svc.can_view_observation(session, user, obs):
            st.write(f"#{req.id} {req.reason} proposed={req.proposed_numeric or req.proposed_text}")
            if st.button("Accept correction", key=f"ca{req.id}"):
                health_svc.review_correction(session, user, req.id, True)
                st.rerun()
            if st.button("Reject correction", key=f"cj{req.id}"):
                health_svc.review_correction(session, user, req.id, False)
                st.rerun()
    st.subheader("Upload report for this patient")
    uploaded = st.file_uploader("File", type=["pdf", "png", "jpg", "jpeg", "tif", "tiff", "webp"])
    rtype = st.selectbox("Type", ["laboratory", "imaging", "prescription", "discharge", "other"])
    if uploaded and st.button("Upload"):
        try:
            report_svc.upload_report(session, user, settings, patient_id=patient_id, filename=uploaded.name, data=uploaded.getvalue(), report_type=rtype)
            st.success("Uploaded. Uploading a report does not itself grant you permission to read it.")
            st.rerun()
        except HMSError as exc:
            st.error(str(exc))
    st.subheader("Reports you can see")
    doc_reports = report_svc.list_patient_reports(session, user, patient_id)
    if not doc_reports:
        st.caption("No reports are currently authorized for display. This does not indicate whether restricted records exist.")
    if len(doc_reports) >= 2:
        with st.expander("Compare Two Reports Side-by-Side"):
            rep_opts = {f"{r.report_code} ({r.original_filename})": r.id for r in doc_reports}
            r_keys = list(rep_opts.keys())
            c_a, c_b = st.columns(2)
            sel_a = c_a.selectbox("Report A", r_keys, index=0, key="doc_cmp_a")
            sel_b = c_b.selectbox("Report B", r_keys, index=min(1, len(r_keys) - 1), key="doc_cmp_b")
            if sel_a and sel_b and rep_opts[sel_a] != rep_opts[sel_b]:
                comp = report_svc.get_report_comparison_data(session, user, rep_opts[sel_a], rep_opts[sel_b])
                st.caption(f"Content text similarity score: **{comp['text_similarity']:.1%}**")
                for item in comp["comparison_items"]:
                    col1, col2 = st.columns(2)
                    match_ico = "✅" if item["matches"] else "⚠️"
                    crit_ico = "🚨 " if item["is_critical"] else ""
                    col1.write(f"{crit_ico}**{item['test_name']}**: {item['value_a']}")
                    col2.write(f"{match_ico} **{item['test_name']}**: {item['value_b']}")

    for report in doc_reports:
        canonical_str = " [CANONICAL MASTER]" if report.is_canonical else f" [SUBORDINATE TO #{report.canonical_report_id}]"
        st.write(f"**{report.report_code}** ({report.report_type}){canonical_str} | processing={report.processing_status.value} | clinical={report.clinical_review_status.value}")
        try:
            rec, data = report_svc.read_report_bytes(session, user, report.id)
            st.download_button("Download report", data=data, file_name=rec.original_filename, key=f"dl_doc_{report.id}")
        except HMSError:
            pass

        dups = report_svc.list_duplicate_candidates_for_report(session, user, report.id)
        if dups:
            with st.expander(f"⚠️ Duplicate Candidates ({len(dups)}) for {report.report_code}"):
                for d in dups:
                    other_id = d.existing_report_id if d.new_report_id == report.id else d.new_report_id
                    st.write(f"Candidate #{d.id}: Match with Report #{other_id} [{d.warning_level.value}] status={d.status.value}")
                    st.caption(d.rationale)
                    c_btn1, c_btn2 = st.columns(2)
                    if c_btn1.button(f"Set #{report.id} as Canonical Master", key=f"can_{report.id}_{d.id}"):
                        report_svc.set_canonical_report(
                            session, user, canonical_report_id=report.id, subordinate_report_ids=[other_id],
                            decision_type="confirmed_duplicate", rationale="Adjudicated by doctor in portal",
                        )
                        st.success(f"Report #{report.id} designated as Canonical Master.")
                        st.rerun()
                    if c_btn2.button(f"Set #{other_id} as Canonical Master", key=f"can_sub_{other_id}_{d.id}"):
                        report_svc.set_canonical_report(
                            session, user, canonical_report_id=other_id, subordinate_report_ids=[report.id],
                            decision_type="confirmed_duplicate", rationale="Adjudicated by doctor in portal",
                        )
                        st.success(f"Report #{other_id} designated as Canonical Master.")
                        st.rerun()

        rows = list(session.scalars(select(ReportObservation).where(ReportObservation.report_id == report.id)))
        ids = []
        for row in rows:
            crit_badge = "🚨 CRITICAL " if row.is_critical else ""
            ref_badge = f" [Ref: {row.reference_range}]" if row.reference_range else ""
            st.caption(f"{crit_badge}{row.test_name}: {row.value_text} {row.unit or ''}{ref_badge} (flagged={row.flagged})")
            if st.checkbox("Accept finding", key=f"af{row.id}", value=not row.flagged):
                ids.append(row.id)
        if st.button("Finalize clinical review", key=f"fin{report.id}"):
            try:
                report_svc.finalize_report_review(session, user, report.id, ids)
                st.success("Marked clinically reviewed. OCR success alone is not a clinical review.")
                st.rerun()
            except HMSError as exc:
                st.error(str(exc))


def _emergency(session, user, doctor):
    st.warning("This workflow is an academic prototype and is not a substitute for local emergency procedures.")
    st.caption("Request the patient profile, reports, and/or observations needed. You do not need to know hidden report or observation numbers; an Admin can select a narrower set during review.")
    st.caption("Restricted or highly restricted records still require a separate record-level permission, even after an emergency grant is approved.")
    code = st.text_input("Patient code")
    reason = st.text_area("Reason")
    urgency = st.selectbox("Urgency", list(Urgency), format_func=lambda u: u.value)
    ctx = st.text_area("Clinical context")
    request_profile = st.checkbox("Request patient profile access")
    request_all_reports = st.checkbox("Request access to patient reports")
    request_all_observations = st.checkbox("Request access to patient observations")
    if st.button("Submit emergency request"):
        patient = session.scalar(select(Patient).where(Patient.patient_code == code.strip().upper()))
        if patient is None:
            st.error("Patient not found.")
        else:
            try:
                scope = {
                    "profile": request_profile,
                    "all_reports": request_all_reports,
                    "all_observations": request_all_observations,
                }
                access_svc.request_emergency_access(
                    session, user, patient_id=patient.id, reason=reason, urgency=urgency,
                    clinical_context=ctx, requested_scope=scope,
                )
                st.success("Submitted for administrator review. Access is not granted by this form alone.")
                st.rerun()
            except (HMSError, ValueError) as exc:
                st.error(str(exc))
    st.subheader("Your emergency requests")
    for req in session.scalars(select(EmergencyAccessRequest).where(EmergencyAccessRequest.doctor_id == doctor.id)):
        st.write(f"Emergency request #{req.id} · status={req.status.value} · patient={req.patient_id}")
    active_grants = list(session.scalars(select(EmergencyAccessGrant).where(
        EmergencyAccessGrant.doctor_id == doctor.id,
        EmergencyAccessGrant.revoked_at.is_(None),
        EmergencyAccessGrant.expires_at > datetime.utcnow(),
    ).order_by(EmergencyAccessGrant.granted_at.desc())))
    st.subheader("Patients available under active emergency grants")
    if not active_grants:
        st.caption("No active emergency grants.")
    for grant in active_grants:
        patient = session.get(Patient, grant.patient_id)
        if patient is None:
            continue
        with st.expander(f"{patient.patient_code} · grant #{grant.id}"):
            scope = grant.approved_scope or {}
            if scope.get("profile") and access_svc.can_view_patient_profile(session, user, patient.id):
                st.write(f"Patient: {patient.full_name} · code {patient.patient_code}")
            if scope.get("all_reports") or scope.get("report_ids"):
                reports = list(session.scalars(select(MedicalReport).where(MedicalReport.patient_id == patient.id)))
                for report in reports:
                    if not access_svc.can_view_report(session, user, report):
                        continue
                    st.write(f"Raw report {report.report_code} · {report.report_type}")
                    try:
                        rec, data = report_svc.read_report_bytes(session, user, report.id)
                        st.download_button("Download raw report", data=data,
                            file_name=rec.original_filename, key=f"emergency_report_{grant.id}_{report.id}")
                    except HMSError as exc:
                        st.error(str(exc))
            if scope.get("all_observations") or scope.get("observation_ids"):
                observations = list(session.scalars(select(PatientObservation).where(
                    PatientObservation.patient_id == patient.id)))
                for observation in observations:
                    if not access_svc.can_view_observation(session, user, observation):
                        continue
                    version = current_version(session, user, observation.id)
                    if version:
                        st.write(f"Observation #{observation.id} · {version.value_numeric or version.value_text} {version.unit or ''}")


def _transfers(session, user, doctor):
    identifiers = access_svc.list_relationship_identifiers(session, user)
    if identifiers:
        patient_codes = {identifier.patient_code: identifier.id for identifier in identifiers}
        patient_code = st.selectbox("Patient", list(patient_codes))
        patient_id = patient_codes[patient_code]
        doctors = [d for d in session.scalars(select(Doctor).where(Doctor.id != doctor.id, Doctor.approval_status == ApprovalStatus.APPROVED))]
        recv = st.selectbox("Receiving doctor", doctors, format_func=lambda d: d.full_name)
        reports = report_svc.list_patient_reports(session, user, patient_id)
        selected = st.multiselect("Reports", reports, format_func=lambda r: r.report_code)
        reason = st.text_input("Reason")
        if st.button("Submit transfer"):
            try:
                access_svc.create_transfer(
                    session, user, patient_id=patient_id, receiving_doctor_id=recv.id, reason=reason,
                    items=[("report", r.id) for r in selected],
                )
                st.success("Transfer recorded. Content is disclosed only after required patient consent or standing transfer authorization.")
                st.rerun()
            except HMSError as exc:
                st.error(str(exc))
    st.subheader("Incoming transfers")
    for t in session.scalars(select(PatientTransfer).where(PatientTransfer.receiving_doctor_id == doctor.id)):
        st.write(f"#{t.id} status={t.status.value} reason={t.reason} basis={t.authorization_basis}")
        if t.status == TransferStatus.PENDING_RECIPIENT:
            if st.button("Accept transfer", key=f"ta{t.id}"):
                access_svc.resolve_transfer(session, user, t.id, True)
                st.rerun()
            if st.button("Reject transfer", key=f"tj{t.id}"):
                access_svc.resolve_transfer(session, user, t.id, False)
                st.rerun()
        if t.status == TransferStatus.COMPLETED:
            st.caption("Approved transfer package")
            for item in t.items:
                if item.item_type == "report":
                    report = session.get(MedicalReport, item.item_id)
                    if report and access_svc.can_view_report(session, user, report):
                        st.write(f"Report {report.report_code} — {report.report_type}")
                        try:
                            rec, data = report_svc.read_report_bytes(session, user, report.id)
                            st.download_button("Download transferred report", data=data,
                                file_name=rec.original_filename, key=f"transfer_report_{t.id}_{report.id}")
                        except HMSError as exc:
                            st.error(str(exc))
                elif item.item_type == "observation":
                    obs = session.get(PatientObservation, item.item_id)
                    if obs and access_svc.can_view_observation(session, user, obs):
                        version = current_version(session, user, obs.id)
                        st.write(f"Observation {obs.id}: {obs.type.name} — {version.value_numeric or version.value_text} {version.unit or ''}")
