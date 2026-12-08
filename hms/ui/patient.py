from __future__ import annotations

from datetime import date, datetime, time, timedelta

import streamlit as st
from sqlalchemy import select
from sqlalchemy.orm import Session

from hms.audit import query_patient_access_history
from hms.config import Settings
from hms.errors import HMSError
from hms.models import (
    AccessDirection,
    Appointment,
    AccessHistory,
    AccessRequest,
    ClinicalEntry,
    ClinicalEntryAccessGrant,
    CorrectionRequest,
    Doctor,
    DoctorPatientAccess,
    DoctorSchedule,
    DoctorLeave,
    DoctorWorkplace,
    EmergencyAccessGrant,
    HealthcareFacility,
    PatientLegalProxy,
    PatientTransfer,
    ObservationAccessGrant,
    ReportAccessGrant,
    ReportDuplicateCandidate,
    RequestStatus,
    ReviewStatus,
    TransferStatus,
    User,
    DiagnosticService, DiagnosticSlot, DiagnosticBooking, DiagnosticResult, DiagnosticResultAccessGrant,
    Admission, Bed, Ward,
    PrivacyRequest,
    MedicalReport, PatientObservation, RestrictedRecordAccess, ClinicalReport, Prescription,
)
from hms.services import access as access_svc
from hms.services import directory as dir_svc
from hms.services import health as health_svc
from hms.services import reports as report_svc
from hms.services.auth import require_patient
from hms.services.health import current_version
from hms.services import appointments as appointment_svc
from hms.ui.common import appointment_day_groups
from hms.services import operations as ops_svc
from hms.services import sensitivity as sensitivity_svc
from hms.services import diagnostics as diagnostic_svc
from hms.services import diagnostic_ai as diagnostic_ai_svc
from hms.services.notifications import list_notifications


def render_patient(session: Session, user: User, settings: Settings) -> None:
    patient = require_patient(session, user)
    st.title("Patient portal")
    st.info(f"Patient code: `{patient.patient_code}` — keep this identifier for doctor requests.")
    unread=[n for n in list_notifications(session,user,unread_only=True,limit=30)
            if n.category.value=="appointment" and n.entity_type=="appointment"]
    for note in unread:
        st.warning(f"{note.title}: {note.message}")
    page = st.sidebar.radio(
        "Patient menu",
        [
            "Profile",
            "Appointments",
            "Admissions",
            "Diagnostic Tests",
            "Health measurements",
            "History panels",
            "Reports",
            "Clinical reports & prescriptions",
            "Doctors & facilities",
            "Sharing & transfers",
            "Emergency history",
            "Access History & Disclosures",
        ],
    )
    if page == "Profile":
        _profile(session, user, patient)
    elif page == "Appointments":
        _appointments(session, user, patient)
    elif page == "Admissions":
        _patient_admissions(session, user, patient)
    elif page == "Diagnostic Tests":
        _diagnostic_tests(session, user, patient)
    elif page == "Health measurements":
        _measurements(session, user, patient)
    elif page == "History panels":
        _history(session, user, patient)
    elif page == "Reports":
        _reports(session, user, patient, settings)
    elif page == "Clinical reports & prescriptions":
        _clinical_documents(session, user, patient)
    elif page == "Doctors & facilities":
        _directory(session, user, patient)
    elif page == "Sharing & transfers":
        _sharing(session, user, patient)
    elif page == "Access History & Disclosures":
        _access_history_tab(session, user)
    else:
        _emergency_history(session, patient)


def _clinical_documents(session, user, patient):
    from hms.services import clinical as clinical_svc

    st.subheader("Finalized clinical reports")
    reports, prescriptions = clinical_svc.patient_finalized_documents(session, user, patient.id)
    if not reports:
        st.info("No finalized clinical reports have been released to this patient account yet.")
    for report in reports:
        doctor = session.get(Doctor, report.doctor_id)
        appointment = session.get(Appointment, report.appointment_id)
        latest = clinical_svc.report_latest_version(session, report)
        with st.expander(f"Report #{report.id} · {doctor.full_name if doctor else 'Doctor'} · {report.finalized_at:%Y-%m-%d %H:%M} UTC" + (f" · amendment of #{report.amendment_of_id}" if report.amendment_of_id else "")):
            if appointment:
                st.caption(f"Encounter date: {appointment.starts_at:%Y-%m-%d %H:%M}")
            if latest:
                for label, key in (("Presenting complaints", "presenting_complaints"), ("Symptoms and duration", "symptoms_duration"), ("Relevant medical history", "relevant_history"), ("Examination findings", "examination_findings"), ("Assessment / provisional impression", "assessment"), ("Treatment / follow-up plan", "treatment_follow_up_plan")):
                    st.write(f"**{label}:** {latest.content.get(key) or '—'}")
                st.caption(f"Version {latest.version_number}; authored by the encounter doctor.")
            level = st.selectbox("Record sensitivity", ["standard", "restricted", "highly_restricted"],
                index=["standard", "restricted", "highly_restricted"].index(report.sensitivity), key=f"clinical_sens_{report.id}")
            if level != report.sensitivity and st.button("Update sensitivity", key=f"clinical_sens_save_{report.id}"):
                sensitivity_svc.set_sensitivity(session, user, "clinical_report", report.id, level)
                st.rerun()
    st.subheader("Finalized prescriptions")
    if not prescriptions:
        st.info("No finalized prescriptions have been released to this patient account yet.")
    for prescription in prescriptions:
        doctor = session.get(Doctor, prescription.doctor_id)
        latest = clinical_svc.prescription_latest_version(session, prescription)
        with st.expander(f"Prescription #{prescription.id} · {doctor.full_name if doctor else 'Doctor'} · {prescription.finalized_at:%Y-%m-%d %H:%M} UTC" + (f" · amendment of #{prescription.amendment_of_id}" if prescription.amendment_of_id else "")):
            if latest:
                for item in latest.items:
                    st.write(f"{item['name']} · {item['composition'] or 'composition not specified'} · {item['strength']} · {item['dosage_form']}")
                    st.write(f"Dose: {item['dose']} · Route: {item['route']} · Frequency: {item['frequency']} · Duration: {item['duration']}")
                    if item.get("instructions"):
                        st.caption(item["instructions"])
            st.caption(f"Version {latest.version_number if latest else '—'} · finalized and released by the encounter doctor.")
            level = st.selectbox("Record sensitivity", ["standard", "restricted", "highly_restricted"],
                index=["standard", "restricted", "highly_restricted"].index(prescription.sensitivity), key=f"rx_sens_{prescription.id}")
            if level != prescription.sensitivity and st.button("Update sensitivity", key=f"rx_sens_save_{prescription.id}"):
                sensitivity_svc.set_sensitivity(session, user, "prescription", prescription.id, level)
                st.rerun()


def _patient_admissions(session, user, patient):
    st.subheader("My admissions")
    rows = ops_svc.patient_admissions(session, user, patient.id)
    if not rows:
        st.info("No admission history is recorded.")
    for row in rows:
        bed = session.get(Bed, row.bed_id)
        ward = session.get(Ward, bed.ward_id) if bed else None
        st.write(f"{row.status.title()} · {ward.name if ward else 'Ward'} / {bed.name if bed else 'Bed'} · admitted {row.admitted_at:%Y-%m-%d %H:%M}")
        if row.treating_doctor_id:
            doctor = session.get(Doctor, row.treating_doctor_id)
            st.caption(f"Treating doctor: {doctor.full_name if doctor else 'Doctor'}")
        if row.discharged_at:
            st.caption(f"Discharged {row.discharged_at:%Y-%m-%d %H:%M} · {row.discharge_summary or ''}")


def _diagnostic_tests(session, user, patient):
    st.subheader("Hospital diagnostic tests")
    services = list(session.scalars(select(DiagnosticService).where(DiagnosticService.active.is_(True)).order_by(DiagnosticService.name)))
    if not services:
        st.info("No diagnostic services are available for booking.")
    else:
        smap = {f"{s.name} · {s.service_type.title()}{' · referral required' if s.requires_referral else ''}": s for s in services}
        chosen = st.selectbox("Test", list(smap))
        service = smap[chosen]
        slots = list(session.scalars(select(DiagnosticSlot).where(
            DiagnosticSlot.service_id == service.id, DiagnosticSlot.active.is_(True),
            DiagnosticSlot.reserved_count < DiagnosticSlot.capacity,
            DiagnosticSlot.starts_at > datetime.now(),
        ).order_by(DiagnosticSlot.starts_at)))
        referrals = list(session.scalars(select(ops_svc.DiagnosticReferral).where(
            ops_svc.DiagnosticReferral.patient_id == patient.id,
            ops_svc.DiagnosticReferral.service_id == service.id,
            ops_svc.DiagnosticReferral.status == "active",
        ))) if service.requires_referral else []
        if not slots:
            st.info("No available slots are currently listed for this service.")
        else:
            slotmap = {f"{slot.starts_at:%Y-%m-%d %H:%M} · {slot.capacity-slot.reserved_count} place(s)": slot.id for slot in slots}
            refmap = {f"Referral #{r.id} · doctor #{r.doctor_id} · {r.reason}": r.id for r in referrals}
            if service.requires_referral and not refmap:
                st.info("A valid doctor referral is required; contact your care team.")
            with st.form("patient_diagnostic_booking"):
                slot_label = st.selectbox("Available date and time", list(slotmap))
                referral_label = st.selectbox("Doctor referral", list(refmap)) if refmap else None
                submitted = st.form_submit_button("Confirm test booking", disabled=service.requires_referral and not refmap)
            if submitted:
                try:
                    ops_svc.book_diagnostic(session, user, slotmap[slot_label], refmap[referral_label] if referral_label else None)
                    st.success("Diagnostic test booked.")
                    st.rerun()
                except HMSError as exc:
                    st.error(str(exc))
    st.subheader("My test bookings")
    bookings = list(session.scalars(select(DiagnosticBooking).where(DiagnosticBooking.patient_id == patient.id).order_by(DiagnosticBooking.starts_at.desc())))
    for row in bookings:
        service = session.get(DiagnosticService, row.service_id)
        result = session.scalar(select(DiagnosticResult).where(DiagnosticResult.booking_id == row.id))
        st.write(f"{service.name if service else 'Test'} · {row.starts_at:%Y-%m-%d %H:%M} · {row.status.title()}")
        if result:
            st.info(f"Result #{result.id} · {result.result_type.title()} · test date {result.test_date or 'not recorded'} · verification status: {result.status.replace('_', ' ').title()}")
            if result.result_text:
                st.write(result.result_text)
            if result.readings:
                st.json(result.readings)
            if result.image_path:
                try:
                    from hms.config import load_settings
                    image_bytes = diagnostic_svc.read_result_image(session, load_settings(), user, result.id)
                    st.image(image_bytes, caption=f"Diagnostic image · booking #{row.id}")
                except HMSError as exc:
                    st.error(str(exc))
            level = st.selectbox("Result sensitivity", ["standard", "restricted", "highly_restricted"],
                index=["standard", "restricted", "highly_restricted"].index(result.sensitivity), key=f"diag_sens_{result.id}")
            if level != result.sensitivity and st.button("Update result sensitivity", key=f"diag_sens_save_{result.id}"):
                sensitivity_svc.set_sensitivity(session, user, "diagnostic_result", result.id, level)
                st.rerun()
        elif result:
            st.caption("Result is awaiting verification/release.")


    final_assessments = diagnostic_ai_svc.patient_visible_assessments(session, user)
    if final_assessments:
        st.subheader("Doctor-approved final assessment")
        for review, _result in final_assessments:
            with st.expander(f"Final clinical assessment · {review.reviewed_at:%Y-%m-%d %H:%M} UTC"):
                st.write(review.clinical_assessment)


def _appointments(session, user, patient):
    st.subheader("Book a hospital appointment")
    route = st.selectbox("Booking route", ["By specialty", "General check up", "Not sure about the problem"])
    doctors = dir_svc.public_doctor_directory(session)
    if route == "By specialty":
        specialties = sorted({item.specialization.name for doc in doctors for item in doc.specializations})
        if specialties:
            specialty = st.selectbox("Specialty", specialties)
            doctors = [doc for doc in doctors if any(item.specialization.name == specialty for item in doc.specializations)]
    elif route == "General check up":
        doctors = [doc for doc in doctors if any(item.specialization.code == "general_medicine" for item in doc.specializations)] or doctors
    if not doctors:
        st.info("No approved doctors are listed yet.")
    else:
        doctor_names = {f"{doc.full_name} · {doc.doctor_code}": doc for doc in doctors}
        doctor_label = st.selectbox("Doctor", list(doctor_names))
        doctor = doctor_names[doctor_label]
        today = date.today()
        booking_date_key = f"patient_booking_date_{doctor.id}"
        old_booking_date = st.session_state.get(booking_date_key)
        if old_booking_date and not today <= old_booking_date <= today + timedelta(days=7):
            st.session_state[booking_date_key] = today + timedelta(days=1)
        visit_date = st.date_input(
            "Date (book up to 7 days ahead)", value=today + timedelta(days=1),
            min_value=today, max_value=today + timedelta(days=7),
            key=booking_date_key,
        )
        slots = []
        for workplace in doctor.workplaces:
            if not workplace.active:
                continue
            schedule_rows = dir_svc.schedule_windows_for_date(
                session, doctor.id, workplace.id, visit_date
            )
            active_appointments = list(session.scalars(select(Appointment).where(
                Appointment.doctor_id == doctor.id,
                Appointment.starts_at >= datetime.combine(visit_date, time.min),
                Appointment.starts_at < datetime.combine(visit_date + timedelta(days=1), time.min),
                Appointment.status.notin_(["cancelled", "no_show"]),
            )))
            approved_leaves = list(session.scalars(select(DoctorLeave).where(
                DoctorLeave.doctor_id == doctor.id, DoctorLeave.status == "approved",
                DoctorLeave.starts_at < datetime.combine(visit_date + timedelta(days=1), time.min),
                DoctorLeave.ends_at > datetime.combine(visit_date, time.min),
            )))
            for schedule in schedule_rows:
                for minute in range(schedule.start_minute, schedule.end_minute, schedule.slot_duration_minutes):
                    if minute + schedule.slot_duration_minutes > schedule.end_minute:
                        continue
                    start = datetime.combine(visit_date, time(minute // 60, minute % 60))
                    end = start + timedelta(minutes=schedule.slot_duration_minutes)
                    booked = any(
                        row.starts_at < end and (row.ends_at or row.starts_at + timedelta(minutes=30)) > start
                        for row in active_appointments
                    )
                    doctor_on_leave = any(leave.starts_at < end and leave.ends_at > start for leave in approved_leaves)
                    if not doctor_on_leave:
                        slots.append((start, end, workplace.facility.name if workplace.facility else "Hospital", not booked))
        slots.sort(key=lambda row: row[0])
        available = [row for row in slots if row[3] and row[0] > datetime.now()]
        unavailable = [row for row in slots if not row[3] or row[0] <= datetime.now()]
        for start, end, facility, _ in available:
            st.success(f"{start:%H:%M}–{end:%H:%M} · {facility} · Available")
        for start, end, facility, _ in unavailable:
            st.error(f"{start:%H:%M}–{end:%H:%M} · {facility} · Unavailable")
        if available:
            slot_map = {f"{start:%Y-%m-%d %H:%M}–{end:%H:%M} · {facility}": start
                        for start, end, facility, _ in available}
            selected_slot = st.selectbox("Available appointment slot", list(slot_map))
            reason = st.text_input("Reason for visit")
            appointment_type = {"By specialty": "specialty", "General check up": "general_checkup", "Not sure about the problem": "general_triage"}[route]
            if st.button("Confirm appointment"):
                try:
                    appointment_svc.book_appointment(session, user, doctor.id, slot_map[selected_slot], appointment_type, reason)
                    st.success("Appointment booked.")
                    st.rerun()
                except HMSError as exc:
                    st.error(str(exc))
        elif slots:
            st.info("There are no available future slots on this date.")
        else:
            st.info("This doctor has no published working hours on this day. Choose a date when the doctor is scheduled.")
    st.subheader("My appointments")
    for visit_day, day_rows in appointment_day_groups(appointment_svc.list_appointments(session, user)):
      st.markdown(f"### {visit_day:%A, %d %B %Y}")
      for appointment in day_rows:
        if appointment.needs_reschedule:
            old_doctor = session.get(Doctor, appointment.doctor_id)
            st.warning(f"Action needed: {old_doctor.full_name if old_doctor else 'Your doctor'} is away for the appointment at {appointment.starts_at:%Y-%m-%d %H:%M}. Choose another time with the same doctor or another available doctor at that time.")
            options = appointment_svc.leave_rebooking_options(session, appointment)
            same = [o for o in options if o[0].id == appointment.doctor_id and o[1] != appointment.starts_at]
            other = [o for o in options if o[0].id != appointment.doctor_id and o[1] == appointment.starts_at]
            choice = st.radio("Change this appointment", ["Another time with the same doctor", "Another doctor at the original time"],
                              key=f"leave_choice_{appointment.id}", horizontal=True)
            candidates = same if choice.startswith("Another time") else other
            if candidates:
                labels = {f"{o[0].full_name} · {o[1]:%Y-%m-%d %H:%M}–{o[2]:%H:%M} · {o[3]}": o for o in candidates}
                selected = st.selectbox("Available replacement", list(labels), key=f"leave_option_{appointment.id}")
                if st.button("Confirm appointment change", key=f"leave_change_{appointment.id}"):
                    try:
                        selected_option = labels[selected]
                        appointment_svc.change_leave_affected_appointment(session, user, appointment.id,
                                                                          selected_option[0].id, selected_option[1])
                        st.success("Appointment updated.")
                        st.rerun()
                    except HMSError as exc:
                        st.error(str(exc))
        doctor = session.get(Doctor, appointment.doctor_id)
        st.write(f"{appointment.starts_at:%Y-%m-%d %H:%M} · {doctor.full_name if doctor else 'Doctor'} · {appointment.appointment_type.replace('_', ' ').title()} · {appointment.status.replace('_', ' ').title()}")
        if appointment.status in {"booked", "arrived"} and st.button("Cancel appointment", key=f"cancel_appt_{appointment.id}"):
            try:
                appointment_svc.update_appointment(session, user, appointment.id, "cancelled")
                st.rerun()
            except HMSError as exc:
                st.error(str(exc))


def _profile(session, user, patient):
    with st.form("profile"):
        full_name = st.text_input("Full name", patient.full_name)
        dob = st.date_input("Date of birth", value=patient.date_of_birth)
        sex_options = ["", "female", "male", "other", "prefer_not_to_say"]
        sex_index = sex_options.index(patient.sex) if patient.sex in sex_options else 0
        sex = st.selectbox("Sex", sex_options, index=sex_index)
        phone = st.text_input("Phone", patient.phone or "")
        address = st.text_area("Address", patient.address or "")
        blood = st.text_input("Blood group", patient.blood_group or "")
        ecn = st.text_input("Emergency contact name", patient.emergency_contact_name or "")
        ecp = st.text_input("Emergency contact phone", patient.emergency_contact_phone or "")
        if st.form_submit_button("Save profile"):
            try:
                health_svc.update_patient_profile(
                    session,
                    user,
                    full_name=full_name,
                    date_of_birth=dob,
                    sex=sex or None,
                    phone=phone or None,
                    address=address or None,
                    blood_group=blood or None,
                    emergency_contact_name=ecn or None,
                    emergency_contact_phone=ecp or None,
                )
                st.success("Saved. You can complete remaining sections later.")
                st.rerun()
            except HMSError as exc:
                st.error(str(exc))


def _history(session, user, patient):
    cat = st.selectbox("Section", ["general_history", "allergy", "medication", "condition", "surgery"])
    for entry in health_svc.latest_entries(session, user, patient.id, cat):
        st.write(entry.payload)
    with st.form("hist"):
        text = st.text_input("Description")
        extra = st.text_input("Notes / reaction / date (optional)")
        if st.form_submit_button("Add"):
            try:
                health_svc.add_clinical_entry(session, user, patient.id, cat, {"description": text, "notes": extra})
                st.rerun()
            except HMSError as exc:
                st.error(str(exc))


def _measurements(session, user, patient):
    st.subheader("New measurement")
    kind = st.selectbox("Type", ["blood_pressure", "glucose", "hba1c", "height", "weight", "temperature", "spo2", "eye_prescription"])
    col_d, col_t = st.columns(2)
    with col_d:
        m_date = st.date_input("Measurement date", value=datetime.utcnow().date())
    with col_t:
        m_time = st.time_input("Measurement time", value=datetime.utcnow().time())
    when = datetime.combine(m_date, m_time)
    try:
        if kind == "blood_pressure":
            sys = st.number_input("Systolic (mmHg)", 60, 250, 120)
            dia = st.number_input("Diastolic (mmHg)", 30, 150, 80)
            if st.button("Save BP"):
                health_svc.record_observation(
                    session, user, patient_id=patient.id, type_code=kind, measurement_at=when,
                    payload={"systolic": sys, "diastolic": dia}, unit="mmHg",
                )
                st.success("Saved as patient-submitted (not clinician-verified).")
                st.rerun()
        elif kind == "eye_prescription":
            rs = st.number_input("Right sphere", -30.0, 30.0, 0.0)
            rc = st.number_input("Right cylinder", -15.0, 15.0, 0.0)
            ra = st.number_input("Right axis", 0.0, 180.0, 0.0)
            rva = st.text_input("Right visual acuity")
            ls = st.number_input("Left sphere", -30.0, 30.0, 0.0)
            lc = st.number_input("Left cylinder", -15.0, 15.0, 0.0)
            la = st.number_input("Left axis", 0.0, 180.0, 0.0)
            lva = st.text_input("Left visual acuity")
            if st.button("Save prescription"):
                health_svc.record_observation(
                    session, user, patient_id=patient.id, type_code=kind, measurement_at=when,
                    payload={"right": {"sphere": rs, "cylinder": rc, "axis": ra, "visual_acuity": rva},
                             "left": {"sphere": ls, "cylinder": lc, "axis": la, "visual_acuity": lva}},
                )
                st.success("Saved as patient-submitted.")
                st.rerun()
        elif kind == "glucose":
            u = st.selectbox("Unit", ["mg/dL", "mmol/L"], key="glu_u")
            val = st.number_input(f"Value ({u})", 1.0, 600.0, 95.0 if u == "mg/dL" else 5.3)
            gkind = st.selectbox("Kind", ["fasting", "post_meal", "random"])
            if st.button("Save glucose"):
                health_svc.record_observation(
                    session, user, patient_id=patient.id, type_code=kind, measurement_at=when,
                    value_numeric=val, payload={"kind": gkind}, unit=u,
                )
                st.success("Saved as patient-submitted.")
                st.rerun()
        elif kind == "weight":
            u = st.selectbox("Unit", ["kg", "lbs"], key="wt_u")
            val = st.number_input(f"Value ({u})", 1.0, 1000.0, 70.0 if u == "kg" else 154.0)
            if st.button("Save weight"):
                health_svc.record_observation(
                    session, user, patient_id=patient.id, type_code=kind, measurement_at=when,
                    value_numeric=val, unit=u,
                )
                st.success("Saved as patient-submitted.")
                st.rerun()
        elif kind == "temperature":
            u = st.selectbox("Unit", ["C", "F"], key="temp_u")
            val = st.number_input(f"Value ({u})", 20.0, 115.0, 36.6 if u == "C" else 97.9)
            if st.button("Save temperature"):
                health_svc.record_observation(
                    session, user, patient_id=patient.id, type_code=kind, measurement_at=when,
                    value_numeric=val, unit=u,
                )
                st.success("Saved as patient-submitted.")
                st.rerun()
        elif kind == "height":
            u = st.selectbox("Unit", ["cm", "in"], key="ht_u")
            val = st.number_input(f"Value ({u})", 10.0, 300.0, 170.0 if u == "cm" else 67.0)
            if st.button("Save height"):
                health_svc.record_observation(
                    session, user, patient_id=patient.id, type_code=kind, measurement_at=when,
                    value_numeric=val, unit=u,
                )
                st.success("Saved as patient-submitted.")
                st.rerun()
        elif kind in health_svc.RANGES:
            lo, hi, unit = health_svc.RANGES[kind]
            defaults = {
                "spo2": 98.0,
                "hba1c": 5.7,
            }
            default_v = defaults.get(kind, float(lo))
            val = st.number_input(f"Value ({unit})", min_value=float(lo), max_value=float(hi), value=float(default_v))
            if st.button(f"Save {kind}"):
                health_svc.record_observation(
                    session, user, patient_id=patient.id, type_code=kind, measurement_at=when,
                    value_numeric=val, unit=unit,
                )
                st.success("Saved as patient-submitted.")
                st.rerun()
        else:
            val = st.number_input("Value", value=1.0)
            if st.button("Save"):
                health_svc.record_observation(
                    session, user, patient_id=patient.id, type_code=kind, measurement_at=when, value_numeric=val
                )
                st.success("Saved as patient-submitted.")
                st.rerun()
    except HMSError as exc:
        st.error(str(exc))

    st.subheader("History")
    for obs in health_svc.list_observations(session, user, patient.id):
        ver = current_version(session, user, obs.id)
        verified = "clinician-reviewed" if obs.review_status == ReviewStatus.CLINICALLY_REVIEWED else "patient-submitted / unverified"
        crit_badge = "🚨 [CRITICAL ALERT] " if obs.is_critical else ""
        orig_info = f" (entered: {ver.original_value_numeric} {ver.original_unit})" if ver.original_unit and ver.original_unit != ver.unit else ""
        ref_info = f" [Ref: {ver.reference_range}]" if ver.reference_range else ""
        st.write(f"{crit_badge}{obs.type.name} @ {obs.measurement_at}: {ver.payload or ver.value_numeric} {ver.unit or ''}{orig_info}{ref_info} [{verified}] · sensitivity={obs.sensitivity}")
        level = st.selectbox("Observation sensitivity", ["standard", "restricted", "highly_restricted"],
            index=["standard", "restricted", "highly_restricted"].index(obs.sensitivity), key=f"obs_sens_{obs.id}")
        if level != obs.sensitivity and st.button("Update observation sensitivity", key=f"obs_sens_save_{obs.id}"):
            sensitivity_svc.set_sensitivity(session, user, "observation", obs.id, level)
            st.rerun()
        with st.expander(f"Request correction #{obs.id}"):
            reason = st.text_input("Reason", key=f"cr{obs.id}")
            new_val = st.text_input("Proposed numeric or text", key=f"cv{obs.id}")
            if st.button("Submit correction", key=f"cb{obs.id}"):
                num = None
                try:
                    num = float(new_val)
                except ValueError:
                    num = None
                try:
                    health_svc.request_correction(
                        session, user, obs.id, reason=reason, proposed_numeric=num, proposed_text=None if num is not None else new_val
                    )
                    st.success("Correction requested. The original value is unchanged.")
                except HMSError as exc:
                    st.error(str(exc))
    pending = list(session.scalars(select(CorrectionRequest).where(CorrectionRequest.requested_by == user.id)))
    if pending:
        st.subheader("Correction requests")
        for req in pending:
            st.write(f"#{req.id} status={req.status.value} reason={req.reason}")


def _reports(session, user, patient, settings):
    st.subheader("Upload report")
    uploaded = st.file_uploader("PDF or image", type=["pdf", "png", "jpg", "jpeg", "tif", "tiff", "webp"])
    rtype = st.selectbox("Report type", ["laboratory", "imaging", "prescription", "discharge", "other"])
    sensitivity = st.selectbox("Record sensitivity", ["standard", "restricted", "highly_restricted"],
                               format_func=lambda value: value.replace("_", " ").title())
    rels = list(session.scalars(select(DoctorPatientAccess).where(DoctorPatientAccess.patient_id == patient.id, DoctorPatientAccess.active.is_(True))))
    share_ids = []
    if rels:
        options = {session.get(Doctor, r.doctor_id).full_name: r.doctor_id for r in rels if session.get(Doctor, r.doctor_id)}
        chosen = st.multiselect("Share this report now (optional; default is private)", list(options))
        share_ids = [options[n] for n in chosen]
    share_duration = None
    if share_ids:
        st.info("Accepting a care relationship does not grant medical-record access.")
        share_duration = st.selectbox(
            "Permission duration", list(access_svc.PERMISSION_DURATIONS), index=0, key="upload_share_duration"
        )
    if uploaded and st.button("Upload"):
        try:
            rep = report_svc.upload_report(
                session, user, settings, patient_id=patient.id, filename=uploaded.name, data=uploaded.getvalue(),
                report_type=rtype, share_with_doctor_ids=share_ids, share_duration=share_duration,
                sensitivity=sensitivity,
            )
            st.success("Uploaded. Extraction is unverified until a doctor reviews it.")
            dups = report_svc.list_duplicate_candidates_for_report(session, user, rep.id)
            for d in dups:
                if d.warning_level.value == "level_1_exact":
                    st.error(f"⚠️ Level 1 Exact Duplicate Alert: Exact binary match with Report #{d.existing_report_id}! {d.rationale}")
                elif d.warning_level.value == "level_2_high":
                    st.warning(f"⚠️ Level 2 Duplicate Warning: High probability duplicate of Report #{d.existing_report_id} ({d.similarity_score:.1%}). {d.rationale}")
                else:
                    st.info(f"ℹ️ Level 3 Overlap Notice: Potential overlap with Report #{d.existing_report_id}. {d.rationale}")
            st.rerun()
        except HMSError as exc:
            st.error(str(exc))

    patient_reports = report_svc.list_patient_reports(session, user, patient.id)
    if len(patient_reports) >= 2:
        with st.expander("Compare Two Reports Side-by-Side"):
            rep_opts = {f"{r.report_code} ({r.original_filename})": r.id for r in patient_reports}
            r_keys = list(rep_opts.keys())
            c_a, c_b = st.columns(2)
            sel_a = c_a.selectbox("Report A", r_keys, index=0, key="cmp_a")
            sel_b = c_b.selectbox("Report B", r_keys, index=min(1, len(r_keys) - 1), key="cmp_b")
            if sel_a and sel_b and rep_opts[sel_a] != rep_opts[sel_b]:
                comp = report_svc.get_report_comparison_data(session, user, rep_opts[sel_a], rep_opts[sel_b])
                st.caption(f"Content text similarity score: **{comp['text_similarity']:.1%}**")
                for item in comp["comparison_items"]:
                    col1, col2 = st.columns(2)
                    match_ico = "✅" if item["matches"] else "⚠️"
                    crit_ico = "🚨 " if item["is_critical"] else ""
                    col1.write(f"{crit_ico}**{item['test_name']}**: {item['value_a']}")
                    col2.write(f"{match_ico} **{item['test_name']}**: {item['value_b']}")

    for report in patient_reports:
        canonical_badge = " [CANONICAL MASTER]" if report.is_canonical else f" [SUBORDINATE to #{report.canonical_report_id}]"
        st.write(
            f"{report.report_code} | {report.report_type}{canonical_badge} | uploaded {report.uploaded_at} | "
            f"sensitivity={report.sensitivity.replace('_', ' ')} | processing={report.processing_status.value} | clinical={report.clinical_review_status.value}"
        )
        level = st.selectbox("Sensitivity", ["standard", "restricted", "highly_restricted"],
                             index=["standard", "restricted", "highly_restricted"].index(report.sensitivity),
                             key=f"sensitivity_report_{report.id}")
        if level != report.sensitivity and st.button("Update sensitivity", key=f"sensitivity_save_{report.id}"):
            sensitivity_svc.set_sensitivity(session, user, "medical_report", report.id, level)
            st.rerun()
        try:
            rec, data = report_svc.read_report_bytes(session, user, report.id)
            st.download_button("Download original", data=data, file_name=rec.original_filename, key=f"dl_{report.id}")
        except HMSError as exc:
            st.caption(f"Download unavailable: {exc}")
        from hms.models import ReportObservation

        for row in session.scalars(select(ReportObservation).where(ReportObservation.report_id == report.id)):
            crit_mark = "🚨 CRITICAL " if row.is_critical else ""
            ref_str = f" [Ref: {row.reference_range}]" if row.reference_range else ""
            st.caption(f"{crit_mark}{row.test_name}: {row.value_text} {row.unit or ''}{ref_str} snippet={row.source_snippet[:80]}")
            if st.button("Flag error", key=f"fl{row.id}"):
                try:
                    report_svc.flag_report_observation(session, user, row.id)
                    st.rerun()
                except HMSError as exc:
                    st.error(str(exc))


def _directory(session, user, patient):
    st.subheader("Facilities")
    for fac in dir_svc.list_active_facilities(session):
        st.write(f"{fac.facility_code} {fac.name} ({fac.facility_type.value}) {fac.city or ''}")
    st.subheader("Doctors")
    for doc in dir_svc.public_doctor_directory(session):
        specs = ", ".join(s.specialization.name for s in doc.specializations)
        st.write(f"{doc.doctor_code} {doc.full_name} — {specs}")
        for wp in doc.workplaces:
            if not wp.active or not wp.facility or wp.facility.status.value!="active":
                continue
            decision = dir_svc.availability_decision(session, doc.id, wp.id)
            st.caption(
                f"Workplace {wp.facility.name if wp.facility else wp.facility_id}: "
                f"{'available now' if decision.available else 'not available'} — {'; '.join(decision.reasons)}"
            )
            for sch in session.scalars(select(DoctorSchedule).where(DoctorSchedule.workplace_id == wp.id)):
                st.caption(f"  weekday {sch.weekday} {dir_svc.minutes_to_label(sch.start_minute)}-{dir_svc.minutes_to_label(sch.end_minute)}")
        if st.button("Request relationship", key=f"req{doc.id}"):
            try:
                access_svc.request_relationship(session, user, doctor_id=doc.id)
                st.success("Request sent.")
            except HMSError as exc:
                st.error(str(exc))
    outgoing_requests = list(session.scalars(select(AccessRequest).where(
        AccessRequest.patient_id == patient.id,
        AccessRequest.direction == AccessDirection.PATIENT_TO_DOCTOR,
        AccessRequest.status == RequestStatus.PENDING,
    ).order_by(AccessRequest.created_at.desc())))
    if outgoing_requests:
        st.subheader("Your pending doctor requests")
        for req in outgoing_requests:
            doctor = session.get(Doctor, req.doctor_id)
            st.info(f"Pending with {doctor.full_name if doctor else 'doctor'} · request #{req.id}")
    st.subheader("Incoming doctor requests")
    rows = session.scalars(
        select(AccessRequest).where(
            AccessRequest.patient_id == patient.id,
            AccessRequest.direction == AccessDirection.DOCTOR_TO_PATIENT,
            AccessRequest.status == RequestStatus.PENDING,
        )
    )
    for req in rows:
        st.write(f"Request #{req.id} from doctor id {req.doctor_id}: {req.message or ''}")
        c1, c2 = st.columns(2)
        if c1.button("Accept", key=f"a{req.id}"):
            access_svc.resolve_relationship(session, user, req.id, True)
            st.rerun()
        if c2.button("Reject", key=f"r{req.id}"):
            access_svc.resolve_relationship(session, user, req.id, False)
            st.rerun()


def _sharing(session, user, patient):
    st.info("Accepting a care relationship does not automatically grant medical-record access.")
    rels = list(session.scalars(select(DoctorPatientAccess).where(DoctorPatientAccess.patient_id == patient.id)))
    for rel in rels:
        doc = session.get(Doctor, rel.doctor_id)
        st.write(f"{doc.full_name if doc else rel.doctor_id} active={rel.active} allow_transfers={rel.allow_transfers}")
        if rel.active:
            if st.button("Revoke relationship", key=f"rv{rel.id}"):
                access_svc.revoke_relationship(session, user, rel.doctor_id, patient.id)
                st.rerun()
            allow = st.checkbox("Authorize routine transfers by this doctor", value=rel.allow_transfers, key=f"tr{rel.id}")
            if allow != rel.allow_transfers and st.button("Save transfer authorization", key=f"ts{rel.id}"):
                access_svc.set_transfer_authorization(session, user, rel.doctor_id, allow)
                st.rerun()
            reports = report_svc.list_patient_reports(session, user, patient.id)
            labels = {f"{r.report_code} {r.report_type}": r.id for r in reports}
            dur_choice = st.selectbox(
                "Access duration", list(access_svc.PERMISSION_DURATIONS), index=0, key=f"dur_{rel.id}"
            )
            pick = st.selectbox("Share one existing report", ["", *labels], key=f"sg{rel.id}")
            if pick and st.button("Grant report", key=f"gg{rel.id}"):
                access_svc.grant_report_access(session, user, doctor_id=rel.doctor_id, report_id=labels[pick], duration=dur_choice)
                st.success(f"Granted for this report only ({dur_choice}).")
                st.rerun()
            cat = st.selectbox("Share existing category", ["", "laboratory", "imaging", "prescription", "discharge", "other"], key=f"cg{rel.id}")
            if cat and st.button("Grant category (existing reports only)", key=f"cgb{rel.id}"):
                access_svc.grant_report_access(session, user, doctor_id=rel.doctor_id, category=cat, duration=dur_choice)
                st.success(f"Category grant applies only to reports already uploaded ({dur_choice}).")
                st.rerun()
            observations = health_svc.list_observations(session, user, patient.id)
            obs_labels = {f"Observation #{o.id} — {o.type.name}": o.id for o in observations}
            obs_pick = st.selectbox("Share one observation", ["", *obs_labels], key=f"og_{rel.id}")
            if obs_pick and st.button("Grant observation", key=f"ogb_{rel.id}"):
                access_svc.grant_observation_access(
                    session, user, doctor_id=rel.doctor_id, observation_id=obs_labels[obs_pick], duration=dur_choice
                )
                st.success(f"Observation access granted ({dur_choice}).")
                st.rerun()
            history_entries = [
                entry for category in ["general_history", "allergy", "medication", "condition", "surgery"]
                for entry in health_svc.latest_entries(session, user, patient.id, category)
            ]
            entry_labels = {
                f"{entry.category} — entry #{entry.id} ({entry.created_at:%Y-%m-%d})": entry.id
                for entry in history_entries
            }
            entry_pick = st.selectbox("Share one history entry", ["", *entry_labels], key=f"hg_{rel.id}")
            if entry_pick and st.button("Grant history entry", key=f"hgb_{rel.id}"):
                access_svc.grant_clinical_entry_access(
                    session, user, doctor_id=rel.doctor_id, entry_id=entry_labels[entry_pick], duration=dur_choice
                )
                st.success(f"History-entry access granted ({dur_choice}).")
                st.rerun()
    st.subheader("Diagnostic result permissions")
    result_rows = [(booking, service, result) for booking, service, result in diagnostic_svc.patient_results(session, user) if result]
    active_relationships = [rel for rel in rels if rel.active and session.get(Doctor, rel.doctor_id)]
    if result_rows and active_relationships:
        result_labels = {
            f"Result #{result.id} · {service.name if service else 'Test'} · booking #{booking.id}": result.id
            for booking, service, result in result_rows
        }
        doctor_labels = {session.get(Doctor, rel.doctor_id).full_name: rel.doctor_id for rel in active_relationships}
        with st.form("diagnostic_result_permission_form"):
            chosen_result = st.selectbox("Diagnostic result", list(result_labels))
            chosen_doctor = st.selectbox("Doctor", list(doctor_labels))
            chosen_duration = st.selectbox("Permission duration", list(access_svc.PERMISSION_DURATIONS))
            grant_submit = st.form_submit_button("Authorize diagnostic result")
        if grant_submit:
            try:
                diagnostic_svc.grant_result_access(
                    session, user, doctor_labels[chosen_doctor], result_labels[chosen_result], chosen_duration)
                st.success("The doctor can access this result while the relationship and permission remain active.")
                st.rerun()
            except HMSError as exc:
                st.error(str(exc))
    for grant in session.scalars(select(DiagnosticResultAccessGrant).where(
        DiagnosticResultAccessGrant.patient_id == patient.id
    ).order_by(DiagnosticResultAccessGrant.created_at.desc())):
        doctor = session.get(Doctor, grant.doctor_id)
        active = not grant.revoked_at and (grant.expires_at is None or grant.expires_at > datetime.utcnow())
        expiry = "until revoked" if grant.expires_at is None else f"expires {grant.expires_at:%Y-%m-%d %H:%M} UTC"
        st.write(f"Grant #{grant.id} · {doctor.full_name if doctor else 'Doctor'} · result #{grant.result_id} · {expiry} · {'active' if active else 'expired/revoked'}")
        if active and st.button("Revoke diagnostic result access", key=f"diag_revoke_{grant.id}"):
            diagnostic_svc.revoke_result_access(session, user, grant.id)
            st.rerun()
    st.subheader("Grants")
    for g in session.scalars(select(ReportAccessGrant).where(ReportAccessGrant.patient_id == patient.id)):
        expired = g.expires_at is not None and g.expires_at <= datetime.utcnow()
        status = "revoked" if g.revoked_at else ("expired" if expired or not g.active else "active")
        exp_label = f"expires {g.expires_at:%Y-%m-%d %H:%M} UTC" if g.expires_at else "until revoked"
        st.write(f"#{g.id} doctor={g.doctor_id} {g.grant_type.value} report={g.report_id} cat={g.category} status={status} [{exp_label}]")
        if g.active and st.button("Revoke grant", key=f"rg{g.id}"):
            access_svc.revoke_grant(session, user, g.id)
            st.rerun()
    for model, kind, field, title in [
        (ObservationAccessGrant, "observation", "observation_id", "Observation permissions"),
        (ClinicalEntryAccessGrant, "history", "entry_id", "History permissions"),
    ]:
        st.subheader(title)
        for grant in session.scalars(select(model).where(model.patient_id == patient.id)):
            expired = grant.expires_at is not None and grant.expires_at <= datetime.utcnow()
            status = "revoked" if grant.revoked_at else ("expired" if expired or not grant.active else "active")
            expiry = f"expires {grant.expires_at:%Y-%m-%d %H:%M} UTC" if grant.expires_at else "until revoked"
            st.write(f"#{grant.id} doctor={grant.doctor_id} {kind} #{getattr(grant, field)} status={status} [{expiry}]")
            if grant.active and st.button("Revoke permission", key=f"revoke_{kind}_{grant.id}"):
                access_svc.revoke_record_grant(session, user, grant_kind=kind, grant_id=grant.id)
                st.rerun()
    st.subheader("Restricted record permissions")
    restricted_records = []
    for model, record_type in [(MedicalReport, "medical_report"), (ClinicalReport, "clinical_report"),
                               (PatientObservation, "observation"), (Prescription, "prescription")]:
        for record in session.scalars(select(model).where(
            model.patient_id == patient.id, model.sensitivity.in_(["restricted", "highly_restricted"]))):
            restricted_records.append((record_type, record.id, record.sensitivity))
    for record in session.scalars(select(DiagnosticResult).join(
        DiagnosticBooking, DiagnosticBooking.id == DiagnosticResult.booking_id
    ).where(DiagnosticBooking.patient_id == patient.id,
            DiagnosticResult.sensitivity.in_(["restricted", "highly_restricted"]))):
        restricted_records.append(("diagnostic_result", record.id, record.sensitivity))
    active_doctors = {session.get(Doctor, rel.doctor_id).full_name: rel.doctor_id
                      for rel in rels if rel.active and session.get(Doctor, rel.doctor_id)}
    if restricted_records and active_doctors:
        record_labels = {f"{kind.replace('_', ' ').title()} #{record_id} · {level.replace('_', ' ').title()}": (kind, record_id)
                         for kind, record_id, level in restricted_records}
        with st.form("restricted_record_grant_form"):
            selected_record = st.selectbox("Restricted record", list(record_labels))
            selected_doctor = st.selectbox("Doctor", list(active_doctors))
            purpose = st.selectbox("Access purpose", sorted(sensitivity_svc.PURPOSES))
            duration = st.selectbox("Permission duration", list(sensitivity_svc.DURATIONS))
            submit_restricted = st.form_submit_button("Authorize this record")
        if submit_restricted:
            kind, record_id = record_labels[selected_record]
            try:
                sensitivity_svc.grant_restricted_record_access(
                    session, user, active_doctors[selected_doctor], kind, record_id, purpose, duration)
                st.success("Record-specific access granted with purpose and expiry.")
                st.rerun()
            except HMSError as exc:
                st.error(str(exc))
    elif not restricted_records:
        st.caption("You have no Restricted or Highly Restricted records to share.")
    for grant in session.scalars(select(RestrictedRecordAccess).where(RestrictedRecordAccess.patient_id == patient.id).order_by(RestrictedRecordAccess.created_at.desc())):
        active = not grant.revoked_at and grant.expires_at > datetime.utcnow()
        st.write(f"{grant.record_type} #{grant.record_id} · doctor #{grant.doctor_id} · purpose {grant.purpose} · expires {grant.expires_at:%Y-%m-%d %H:%M} UTC · {'active' if active else 'expired/revoked'}")
        if active and st.button("Revoke restricted access", key=f"restricted_revoke_{grant.id}"):
            sensitivity_svc.revoke_restricted_access(session, user, grant.id)
            st.rerun()
    st.subheader("Optional privacy review request")
    st.caption("This inbox supplements direct revocation controls above; it does not delay your ability to revoke access yourself.")
    doctor_options = {d.full_name: d.id for d in session.scalars(select(Doctor).join(
        DoctorPatientAccess, DoctorPatientAccess.doctor_id == Doctor.id
    ).where(DoctorPatientAccess.patient_id == patient.id, DoctorPatientAccess.active.is_(True)))}
    with st.form("privacy_request_form"):
        scope = st.selectbox("Request type", ["privacy_review", "relationship_review", "revoke_relationship", "revoke_record_grants"],
                             format_func=lambda value: value.replace("_", " ").title())
        doctor_name = st.selectbox("Related doctor (optional)", ["Not specified", *doctor_options])
        message = st.text_area("Request details", help="For an approved revoke request, the chosen relationship or active record grants are revoked. Direct revoke buttons above take effect immediately.")
        submitted = st.form_submit_button("Submit privacy request")
    if submitted:
        try:
            ops_svc.submit_privacy_request(session, user, scope, message,
                doctor_options.get(doctor_name) if doctor_name != "Not specified" else None)
            st.success("Privacy request submitted to the administrator inbox. Existing direct revocation remains available.")
            st.rerun()
        except HMSError as exc:
            st.error(str(exc))
    for request in session.scalars(select(PrivacyRequest).where(PrivacyRequest.patient_id == patient.id).order_by(PrivacyRequest.created_at.desc())):
        st.caption(f"Request #{request.id} · {request.status.title()} · {request.review_note or request.message}")
    st.subheader("Transfers awaiting your consent")
    for t in session.scalars(select(PatientTransfer).where(PatientTransfer.patient_id == patient.id, PatientTransfer.status == TransferStatus.AWAITING_CONSENT)):
        st.write(f"Transfer #{t.id} reason={t.reason}")
        if st.button("Consent", key=f"tc{t.id}"):
            access_svc.consent_transfer(session, user, t.id, True)
            st.rerun()
        if st.button("Decline", key=f"td{t.id}"):
            access_svc.consent_transfer(session, user, t.id, False)
            st.rerun()
    st.subheader("Consented transfer packages")
    for t in session.scalars(select(PatientTransfer).where(
        PatientTransfer.patient_id == patient.id,
        PatientTransfer.status.in_([TransferStatus.PENDING_RECIPIENT, TransferStatus.COMPLETED]),
    )):
        st.write(f"Transfer #{t.id} to doctor {t.receiving_doctor_id}: {t.status.value}")
        if st.button("Revoke transfer access", key=f"trv{t.id}"):
            access_svc.revoke_transfer(session, user, t.id)
            st.rerun()


def _emergency_history(session, patient):
    grants = list(session.scalars(select(EmergencyAccessGrant).where(EmergencyAccessGrant.patient_id == patient.id)))
    if not grants:
        st.write("No emergency-access disclosures on record.")
        return
    for g in grants:
        st.write(f"Grant #{g.id} doctor={g.doctor_id} expires={g.expires_at} revoked={g.revoked_at}")


def _access_history_tab(session: Session, user: User) -> None:
    st.subheader("Who Accessed My Records (Access Disclosures)")
    try:
        history = query_patient_access_history(session, user)
        if not history:
            st.info("No record access events recorded yet.")
            return
        for item in history:
            actor = session.get(User, item.actor_user_id)
            actor_name = actor.email if actor else f"User #{item.actor_user_id}"
            details_str = f" - {item.details}" if item.details else ""
            st.write(
                f"🕒 **{item.created_at.strftime('%Y-%m-%d %H:%M:%S')} UTC** | "
                f"Action: `{item.action}` | Actor: **{actor_name}** | Report: #{item.report_id or 'N/A'}{details_str}"
            )
    except HMSError as exc:
        st.error(str(exc))
