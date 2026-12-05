from datetime import datetime

import streamlit as st
from sqlalchemy import select
from sqlalchemy.orm import Session

from hms.errors import HMSError
from hms.models import (Nurse, NurseAssignment, NursingTask, ObservationSource,
                        Patient, PatientObservation, Role, User, NursingTaskType,
                        Admission, Bed, Ward)
from hms.services import health as health_svc
from hms.services import nursing as nursing_svc
from hms.services import appointments as appointment_svc
from hms.ui.common import appointment_day_groups
from hms.services import medication as medication_svc
from hms.services import handovers as handover_svc
from hms.services import notifications as notification_svc


def render_nurse(session: Session, user: User) -> None:
    if user.role != Role.NURSE:
        st.error("Nurse access required.")
        return
    nurse = session.scalar(select(Nurse).where(Nurse.user_id == user.id))
    if nurse is None:
        st.error("Nurse profile is missing. Contact an administrator.")
        return
    st.title("Nurse portal")
    st.caption(f"{nurse.full_name} · {nurse.department or 'Hospital nursing'}")
    tabs = st.tabs(["My shift", "Patient queue", "Record observations", "Medication administration", "Shift handover", "Notifications", "Inpatient patients"])
    assignments = list(session.scalars(select(NurseAssignment).where(
        NurseAssignment.nurse_user_id == user.id, NurseAssignment.active.is_(True)
    )))
    patient_ids = [a.patient_id for a in assignments]
    tasks = list(session.scalars(select(NursingTask).where(
        NursingTask.nurse_user_id == user.id, NursingTask.status.notin_(["completed", "cancelled"])
    ).order_by(NursingTask.due_at)))
    with tabs[0]:
        st.metric("Assigned patients", len(patient_ids))
        st.metric("Open tasks", len(tasks))
        if not patient_ids:
            st.info("No patients are assigned to your shift yet.")
        for patient_id in patient_ids:
            patient = session.get(Patient, patient_id)
            if patient:
                st.write(f"**{patient.full_name}** · {patient.patient_code}")
        for task in tasks:
            patient = session.get(Patient, task.patient_id)
            with st.container(border=True):
                due = task.due_at.strftime("%Y-%m-%d %H:%M") if task.due_at else "No due time"
                st.write(f"**{task.title}** · {patient.patient_code if patient else 'Patient'} · {task.priority.title()} · {task.status.replace('_', ' ').title()}")
                st.caption(f"{task.category.replace('_', ' ').title()} · due {due}")
                task_type = session.get(NursingTaskType, task.task_type_id) if task.task_type_id else None
                if task_type:
                    st.caption(f"Type: {task_type.name}")
                if task.instructions:
                    st.caption(task.instructions)
                state = st.selectbox("Update task", ["accepted", "in_progress", "completed", "delayed", "cancelled"], key=f"task_state_{task.id}")
                outcome = st.text_input("Outcome or reason", key=f"task_outcome_{task.id}")
                if st.button("Save task update", key=f"task_save_{task.id}"):
                    try:
                        nursing_svc.update_task(session, user, task.id, state, outcome)
                        st.success("Task updated.")
                        st.rerun()
                    except HMSError as exc:
                        st.error(str(exc))
    with tabs[1]:
        st.subheader("Shared appointment queue")
        queue = appointment_svc.list_appointments(session, user)
        for visit_day, day_rows in appointment_day_groups(queue):
          st.markdown(f"### {visit_day:%A, %d %B %Y}")
          for appointment in day_rows:
            patient = session.get(Patient, appointment.patient_id)
            with st.container(border=True):
                st.write(f"{appointment.starts_at:%Y-%m-%d %H:%M} · {patient.full_name if patient else 'Patient'} · {patient.patient_code if patient else ''}")
                st.caption(f"{appointment.status.replace('_', ' ').title()} · {appointment.appointment_type.replace('_', ' ').title()}")
                if appointment.status in {"booked", "arrived"}:
                    new_status = "arrived" if appointment.status == "booked" else "ready"
                    label = "Verify arrival" if new_status == "arrived" else "Mark ready for doctor"
                    if st.button(label, key=f"queue_{appointment.id}"):
                        appointment_svc.update_appointment(session, user, appointment.id, new_status)
                        st.rerun()
                elif appointment.status == "ready":
                    if st.button("Mark no show", key=f"noshow_{appointment.id}"):
                        appointment_svc.update_appointment(session, user, appointment.id, "no_show")
                        st.rerun()
    with tabs[2]:
        if not patient_ids:
            st.info("Observations can be entered for patients assigned to you.")
        else:
            patient_options = {f"{session.get(Patient, pid).full_name} · {session.get(Patient, pid).patient_code}": pid for pid in patient_ids if session.get(Patient, pid)}
            with st.form("nurse_observation"):
                chosen = st.selectbox("Assigned patient", list(patient_options))
                kind = st.selectbox("Measurement", ["blood_pressure", "heart_rate", "spo2", "temperature", "respiratory_rate", "glucose", "height", "weight"])
                value = st.number_input("Value", min_value=0.0, max_value=1000.0, value=98.0)
                unit = st.text_input("Unit", value={"spo2": "%", "temperature": "C", "glucose": "mg/dL", "height": "cm", "weight": "kg", "heart_rate": "bpm", "respiratory_rate": "breaths/min"}.get(kind, ""))
                systolic = diastolic = None
                if kind == "blood_pressure":
                    systolic = st.number_input("Systolic", 60, 250, 120)
                    diastolic = st.number_input("Diastolic", 30, 150, 80)
                glucose_kind = st.selectbox("Glucose timing", ["fasting", "post_meal", "random"]) if kind == "glucose" else None
                submitted = st.form_submit_button("Record observation")
            if submitted:
                try:
                    health_svc.record_observation(
                        session, user, patient_id=patient_options[chosen], type_code=kind,
                        measurement_at=datetime.utcnow(), value_numeric=None if kind == "blood_pressure" else value,
                        unit=unit or None,
                        payload=(
                            {"systolic": systolic, "diastolic": diastolic} if kind == "blood_pressure"
                            else {"kind": glucose_kind} if kind == "glucose" else None
                        ),
                        source=ObservationSource.NURSE,
                    )
                    st.success("Observation recorded and awaiting clinical review.")
                    st.rerun()
                except HMSError as exc:
                    st.error(str(exc))
    with tabs[3]:
        _medication_administration(session, user)
    with tabs[4]:
        _shift_handovers(session, user, patient_ids)
    with tabs[5]:
        _notifications(session, user)
    with tabs[6]:
        st.subheader("Assigned admitted patients")
        admitted = list(session.scalars(select(Admission).where(
            Admission.patient_id.in_(patient_ids or {-1}), Admission.status == "admitted")))
        if not admitted:
            st.info("No assigned patients are currently admitted.")
        for row in admitted:
            patient = session.get(Patient, row.patient_id)
            bed = session.get(Bed, row.bed_id)
            ward = session.get(Ward, bed.ward_id) if bed else None
            st.write(f"{patient.patient_code if patient else 'Patient'} · {patient.full_name if patient else ''} · {ward.name if ward else 'Ward'} / {bed.name if bed else 'Bed'} · {row.admission_reason}")


def _medication_administration(session, user):
    st.subheader("Medication administration record")
    st.caption("Only finalized prescriptions for patients assigned to you are shown. This prototype does not generate medication schedules or mark doses administered automatically.")
    rows = medication_svc.list_prescriptions_for_assigned_patients(session, user)
    if not rows:
        st.info("No finalized prescriptions are available for your assigned patients.")
    options = {}
    for prescription, version in rows:
        patient = session.get(Patient, prescription.patient_id)
        label = f"Prescription #{prescription.id} · {patient.full_name if patient else 'Patient'} · {len(version.items)} item(s)"
        options[label] = (prescription, version)
        with st.expander(label):
            for item in version.items:
                st.write(f"{item.get('name', 'Medicine')} · {item.get('strength', '')} · {item.get('dose', '')} · {item.get('route', '')} · {item.get('frequency', '')} · {item.get('duration', '')}")
                if item.get("instructions"):
                    st.caption(item["instructions"])
    if options:
        chosen = st.selectbox("Prescription", list(options))
        prescription, version = options[chosen]
        item_labels = [f"{i + 1}. {item.get('name', 'Medicine')} · {item.get('strength', '')}" for i, item in enumerate(version.items)]
        with st.form("medication_administration_event"):
            confirmed = st.checkbox("I confirmed the patient's identity")
            item_label = st.selectbox("Ordered item", item_labels)
            status = st.selectbox("Outcome", sorted(medication_svc.ADMINISTRATION_STATUSES))
            actual_dose = st.text_input("Actual dose")
            actual_route = st.text_input("Actual route")
            response = st.text_area("Patient response or remarks")
            reason = st.text_area("Reason (required unless administered)")
            submitted = st.form_submit_button("Record administration event")
        if submitted:
            if not confirmed:
                st.error("Confirm patient identity before recording this event.")
            else:
                try:
                    medication_svc.record_administration(
                        session, user, prescription_id=prescription.id,
                        prescription_version_id=version.id, item_index=item_labels.index(item_label),
                        status=status, actual_dose=actual_dose, actual_route=actual_route,
                        event_at=datetime.now(), patient_response=response, reason=reason,
                    )
                    st.success("Medication administration event recorded.")
                    st.rerun()
                except HMSError as exc:
                    st.error(str(exc))
    st.subheader("My recent administration events")
    for event in medication_svc.administrations_for_nurse(session, user):
        st.caption(f"{event.event_at:%Y-%m-%d %H:%M} · Rx #{event.prescription_id} · {event.status.title()} · {event.actual_dose or event.reason or ''}")


def _shift_handovers(session, user, patient_ids):
    st.subheader("Prepare shift handover")
    if patient_ids:
        patient_options = {f"{p.full_name} · {p.patient_code}": p.id for pid in patient_ids if (p := session.get(Patient, pid))}
        with st.form("shift_handover"):
            patient_label = st.selectbox("Patient", list(patient_options))
            patient_id = patient_options[patient_label]
            peer_ids = list(session.scalars(select(NurseAssignment.nurse_user_id).where(
                NurseAssignment.patient_id == patient_id, NurseAssignment.active.is_(True),
                NurseAssignment.nurse_user_id != user.id,
            )))
            incoming_map = {session.get(User, uid).email: uid for uid in peer_ids if session.get(User, uid)}
            incoming_label = st.selectbox("Incoming nurse", list(incoming_map)) if incoming_map else None
            status = st.text_area("Current care status")
            open_tasks = list(session.scalars(select(NursingTask).where(
                NursingTask.patient_id == patient_id, NursingTask.nurse_user_id == user.id,
                NursingTask.status.notin_(["completed", "cancelled"]),
            )))
            task_labels = {f"#{t.id} · {t.title}": t.id for t in open_tasks}
            selected_tasks = st.multiselect("Outstanding tasks", list(task_labels))
            observations = list(session.scalars(select(PatientObservation).where(PatientObservation.patient_id == patient_id).order_by(PatientObservation.measurement_at.desc()).limit(50)))
            obs_labels = {f"#{o.id} · {o.measurement_at:%Y-%m-%d %H:%M} · {o.type.name}": o.id for o in observations}
            selected_obs = st.multiselect("Observations needing follow-up", list(obs_labels))
            meds = st.text_area("Pending medication notes")
            updates = st.text_area("Important care updates")
            remarks = st.text_area("Remarks")
            submitted = st.form_submit_button("Create handover", disabled=not incoming_map)
        if submitted and incoming_label:
            try:
                handover_svc.create_handover(
                    session, user, patient_id=patient_options[patient_label],
                    incoming_nurse_user_id=incoming_map[incoming_label], current_care_status=status,
                    outstanding_task_ids=[task_labels[x] for x in selected_tasks],
                    follow_up_observation_ids=[obs_labels[x] for x in selected_obs],
                    pending_medication_notes=meds, care_updates=updates, remarks=remarks,
                )
                st.success("Handover saved and incoming nurse notified.")
                st.rerun()
            except HMSError as exc:
                st.error(str(exc))
        elif not incoming_map:
            st.info("A second active nurse assignment is required for handover.")
    else:
        st.info("You have no active patient assignments.")
    st.subheader("Handover history")
    for row in handover_svc.handovers_for_nurse(session, user):
        patient = session.get(Patient, row.patient_id)
        outgoing, incoming = session.get(User, row.outgoing_nurse_user_id), session.get(User, row.incoming_nurse_user_id)
        with st.expander(f"{patient.patient_code if patient else 'Patient'} · {row.created_at:%Y-%m-%d %H:%M} · {row.status.title()}"):
            st.write(row.current_care_status)
            st.caption(f"Outgoing: {outgoing.email if outgoing else 'Nurse'} · Incoming: {incoming.email if incoming else 'Nurse'}")
            st.write(f"Tasks: {row.outstanding_task_ids} · Follow-up observations: {row.follow_up_observation_ids}")
            if row.pending_medication_notes: st.write(f"Pending medications: {row.pending_medication_notes}")
            if row.care_updates: st.write(f"Care updates: {row.care_updates}")
            if row.remarks: st.write(f"Remarks: {row.remarks}")
            if row.incoming_nurse_user_id == user.id and row.status == "pending":
                if st.button("Acknowledge handover", key=f"ack_handover_{row.id}"):
                    try:
                        handover_svc.acknowledge_handover(session, user, row.id)
                        st.rerun()
                    except HMSError as exc: st.error(str(exc))


def _notifications(session, user):
    st.subheader("Notification center")
    notification_svc.notify_nurse_task_deadlines(session, user)
    count = notification_svc.unread_notification_count(session, user)
    st.caption(f"{count} unread notification(s)")
    if count and st.button("Mark all read"):
        notification_svc.mark_all_read(session, user)
        st.rerun()
    for item in notification_svc.list_notifications(session, user):
        with st.container(border=True):
            st.write(f"**{item.title}** · {item.created_at:%Y-%m-%d %H:%M} · {item.category.value.replace('_', ' ').title()}")
            st.write(item.message)
            if item.entity_type and item.entity_id:
                st.caption(f"Related record: {item.entity_type} #{item.entity_id}")
            if not item.is_read and st.button("Mark read", key=f"notification_read_{item.id}"):
                notification_svc.mark_notification_read(session, user, item.id)
                st.rerun()
